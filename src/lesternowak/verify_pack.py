"""Paquet de vérification aveugle des paires image + texte, et notation de deux lecteurs.

`build_pack` écrit `items.json` + `img/` (montrés aux lecteurs) et `key.json` (jamais montré). Les
pièges sont une image hors du paquet sous une notice tirée au hasard. `score` combine deux
lectures ; le résultat reste `model_suggested`, jamais `validated`. Aucun texte n'est produit :
notices et passages sont recopiés de la tranche. Consigne : docs/verification-lecteurs.md.
"""

from __future__ import annotations

import json
import random
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lesternowak import export
from lesternowak.models import ArtworkRef, ImagePair, LinkStatus, Span

ANSWERS = ("yes", "no", "unsure")
MAX_MISSED_DECOYS = 1  # au-delà, le lecteur est écarté


class PackError(ValueError):
    pass


@dataclass(frozen=True)
class _Entry:
    volume: str  # dossier de la tranche
    pair: ImagePair

    @property
    def image_key(self) -> tuple[str, tuple[float, ...]]:
        return self.pair.figure.source_image_url, tuple(round(v, 3) for v in self.pair.figure.bbox)

    @property
    def works(self) -> set[str]:
        """Œuvres que l'image peut montrer d'après la tranche (vide : inconnu)."""
        p = self.pair
        return {a for a in (p.artwork_id, *p.candidate_artwork_ids) if a}


def build_pack(slices: list[Path], out: Path, sample: int, decoys: int, seed: int) -> dict:
    if sample < 1 or decoys < 0:
        raise PackError("--sample doit être positif et --decoys positif ou nul")
    if len({s.resolve() for s in slices}) != len(slices):
        raise PackError("la même tranche est donnée deux fois")
    entries: list[_Entry] = []
    artworks: dict[str, dict[str, ArtworkRef]] = {}
    spans: dict[str, dict[str, Span]] = {}
    for s in slices:
        v = str(s)
        pairs = export.read_jsonl(s / "pairs.jsonl", ImagePair)
        if not pairs:
            raise PackError(f"{s / 'pairs.jsonl'} absent ou vide : lancer d'abord pairs")
        artworks[v] = {a.id: a for a in export.read_jsonl(s / "artworks.jsonl", ArtworkRef)}
        spans[v] = {sp.id: sp for sp in export.read_jsonl(s / "spans.jsonl", Span)}
        entries += [_Entry(v, p) for p in pairs]

    rng = random.Random(seed)
    eligible = [
        e
        for e in entries
        if e.pair.status == LinkStatus.machine_proposed and e.pair.artwork_id and e.pair.span_ids
    ]
    if not eligible:
        raise PackError("aucune paire proposée à vérifier")
    real = rng.sample(eligible, min(sample, len(eligible)))
    used = {e.image_key for e in real}

    # notices montrables : (tranche, œuvre) -> passages, telles que les paires proposées les donnent
    notices: dict[tuple[str, str], list[str]] = {}
    for e in eligible:
        notices.setdefault((e.volume, e.pair.artwork_id), e.pair.span_ids)  # type: ignore[arg-type]
    notice_keys = list(notices)

    items = [(e.volume, e.pair.artwork_id, e.pair.span_ids, e, "real") for e in real]
    for _ in range(decoys):
        for volume, art in rng.sample(notice_keys, len(notice_keys)):
            free = [e for e in entries if e.image_key not in used]
            # d'abord un autre volume ; sinon une paire non tirée dont l'œuvre connue diffère
            pool = [e for e in free if e.volume != volume] or [
                e for e in free if e.works and art not in e.works
            ]
            if pool:
                img = rng.choice(pool)
                used.add(img.image_key)
                items.append((volume, art, notices[volume, art], img, "decoy"))
                break
        else:
            raise PackError(f"pas assez d'images hors paquet pour {decoys} pièges")
    rng.shuffle(items)

    img_dir = out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    for old in img_dir.glob("item_*.jpg"):
        old.unlink()
    shown, key = [], {}
    for n, (volume, art_id, span_ids, img, kind) in enumerate(items, 1):
        item = f"item_{n:03d}"
        art = artworks[volume][art_id]
        passages = [spans[volume][i] for i in span_ids]
        shutil.copyfile(Path(img.volume) / img.pair.figure.local_path, img_dir / f"{item}.jpg")
        shown.append(
            {
                "item": item,
                "image": f"img/{item}.jpg",
                "notice": art.local_label or art.title,
                "passages": [
                    {"text": sp.text, "view": sp.page_refs[0].view if sp.page_refs else None}
                    for sp in passages
                ],
            }
        )
        key[item] = {
            "kind": kind,
            "pair_id": img.pair.id,
            "shown_artwork": art_id,
            "notice_slice": volume,
            "image_slice": img.volume,
        }
    export.dump_json(out / "items.json", {"items": shown})
    export.dump_json(
        out / "key.json", {"seed": seed, "slices": [str(s) for s in slices], "items": key}
    )
    return {
        "items": len(shown),
        "real": len(real),
        "real_eligible": len(eligible),
        "decoys": decoys,
        "out": str(out),
    }


def read_answers(path: Path, items: set[str]) -> dict[str, dict]:
    """Réponses d'un lecteur : liste (ou {"items": liste}) d'objets avec `item` et `match`."""
    data = json.loads(path.read_text("utf-8"))
    rows = data.get("items") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise PackError(f"{path} : une liste de réponses est attendue")
    out: dict[str, dict] = {}
    for r in rows:
        item = r.get("item")
        if item not in items or item in out:
            raise PackError(f"{path} : item inconnu ou en double : {item!r}")
        if r.get("match") not in ANSWERS:
            raise PackError(f"{path} : {item} : match doit valoir {'/'.join(ANSWERS)}")
        out[item] = r
    if missing := sorted(items - set(out)):
        raise PackError(f"{path} : items sans réponse : {', '.join(missing[:5])}")
    return out


def combine(a: str, b: str) -> str:
    return a if a == b and a in ("yes", "no") else "unresolved"


def score(key_path: Path, readers: list[Path], out: Path) -> dict:
    if len(readers) != 2 or readers[0].resolve() == readers[1].resolve():
        raise PackError("il faut exactement deux fichiers --reader distincts")
    key = json.loads(key_path.read_text("utf-8"))["items"]
    a, b = (read_answers(p, set(key)) for p in readers)
    decoys = [i for i, k in key.items() if k["kind"] == "decoy"]
    info = []
    for path, ans in zip(readers, (a, b), strict=True):
        caught = sum(ans[i]["match"] == "no" for i in decoys)  # « unsure » : piège non repéré
        info.append(
            {
                "file": str(path),
                "decoys_caught": caught,
                "decoys": len(decoys),
                "excluded": len(decoys) - caught > MAX_MISSED_DECOYS,
            }
        )
    excluded = [r["file"] for r in info if r["excluded"]]

    rows = []
    for item, k in key.items():
        # un lecteur écarté : plus deux lectures valables, donc aucun verdict
        verdict = "unresolved" if excluded else combine(a[item]["match"], b[item]["match"])
        row = {
            "pair_id": k["pair_id"],
            "shown_artwork": k["shown_artwork"],
            "kind": k["kind"],
            "reader_a": a[item]["match"],
            "reader_b": b[item]["match"],
        }
        for field, short in (("is_artwork", "artwork"), ("describes_image", "describes")):
            row[f"{short}_a"], row[f"{short}_b"] = a[item].get(field), b[item].get(field)
        row |= {"verdict": verdict, "status": "model_suggested"}
        rows.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")

    real = [r for r in rows if r["kind"] == "real"]
    agree = sum(r["reader_a"] == r["reader_b"] for r in rows)
    notes = ["jugement de modèle (model_suggested), pas une validation humaine"]
    if not decoys:
        notes.append("aucun piège dans le paquet : lecteurs non contrôlés")
    notes += [
        f"lecteur écarté (plus de {MAX_MISSED_DECOYS} piège manqué) : {f} ; tous les verdicts "
        "sont unresolved"
        for f in excluded
    ]
    return {
        "readers": info,
        "items": len(rows),
        "agreement": {
            "same_match": agree,
            "share": round(agree / len(rows), 3) if rows else None,
            "same_match_real": sum(r["reader_a"] == r["reader_b"] for r in real),
            "real": len(real),
        },
        "verdicts_real": dict(Counter(r["verdict"] for r in real)),
        "verdicts_decoys": dict(Counter(r["verdict"] for r in rows if r["kind"] == "decoy")),
        "notes": notes,
        "out": str(out),
    }
