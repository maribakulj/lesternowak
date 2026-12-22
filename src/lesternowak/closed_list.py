"""Liste fermée par ordre des planches : paquet pour deux lecteurs modèles, puis notation.

Une planche `unresolved` encadrée par deux planches au numéro lu ne peut montrer, en principe,
qu'une des notices situées entre ces numéros. `build_pack` écrit `items.json` + `img/` (montrés aux
lecteurs) et `key.json` (jamais montré). Les pièges sont des paires proposées montrées sans leur
propre notice (réponse attendue `none`). `score` écrit les décisions lues par `export-pairs` ; elles
restent `model_suggested`. Aucun texte n'est produit : titres et passages viennent de la tranche.

Réponses d'un lecteur : liste (ou {"items": liste}) d'objets {"item": "u01", "match": ...}, où
`match` est un numéro des candidates, "none" ou "unsure".
"""

from __future__ import annotations

import json
import random
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lesternowak import export
from lesternowak.export_pairs import CLOSED_LIST
from lesternowak.models import ArtworkRef, ImagePair, Link, LinkStatus, Span

MAX_CANDIDATES = 6
MAX_MISSED_DECOYS = 1  # au-delà, le lecteur est écarté
NUMBER = re.compile(r"(\d+)\s*(bis|ter)?")
SUFFIX_RANK = {None: 0, "bis": 1, "ter": 2}


class ClosedListError(ValueError):
    pass


def _order(label: str) -> tuple[int, int] | None:
    m = NUMBER.fullmatch(label)
    return (int(m[1]), SUFFIX_RANK[m[2]]) if m else None


@dataclass(frozen=True)
class _Item:
    slice_dir: Path
    pair: ImagePair
    candidates: list[ArtworkRef]
    decoy: bool


def _slice_items(slice_dir: Path, max_candidates: int) -> tuple[list[_Item], list[_Item], Counter]:
    """(items réels, pièges possibles, paires `unresolved` omises par motif) d'une tranche."""
    pairs = export.read_jsonl(slice_dir / "pairs.jsonl", ImagePair)
    if not pairs:
        raise ClosedListError(f"{slice_dir / 'pairs.jsonl'} absent ou vide : lancer d'abord pairs")
    artworks = export.read_jsonl(slice_dir / "artworks.jsonl", ArtworkRef)
    by_id = {a.id: a for a in artworks}
    numbered = sorted(
        (a for a in artworks if _order(a.catalogue_number or "")),
        key=lambda a: _order(a.catalogue_number),  # type: ignore[arg-type,return-value]
    )
    labels = Counter(a.catalogue_number for a in numbered)

    # planches repères (ordre du fichier = ordre des planches) : indice -> (clé du numéro, œuvre)
    anchors: dict[int, tuple[tuple[int, int], str]] = {}
    for i, p in enumerate(pairs):
        if p.status == LinkStatus.machine_proposed and p.artwork_id in by_id:
            key = _order(by_id[p.artwork_id].catalogue_number or "")
            if key:
                anchors[i] = key, p.artwork_id

    def between(i: int) -> list[ArtworkRef] | None:
        """Notices entre les repères voisins, sans celles qu'une autre planche illustre."""
        before = max((j for j in anchors if j < i), default=None)
        after = min((j for j in anchors if j > i), default=None)
        if before is None or after is None:
            return None
        low, high = anchors[before][0], anchors[after][0]
        if low >= high:
            return None
        illustrated = {art for j, (_, art) in anchors.items() if j != i}
        return [
            a
            for a in numbered
            if low < _order(a.catalogue_number) < high and a.id not in illustrated  # type: ignore[arg-type,operator]
        ]

    real: list[_Item] = []
    decoys: list[_Item] = []
    omitted: Counter[str] = Counter()
    for i, p in enumerate(pairs):
        found = between(i)
        if p.status == LinkStatus.unresolved:
            if found is None:
                omitted["not_framed"] += 1
            elif not found:
                omitted["no_candidate"] += 1
            elif len(found) > max_candidates:
                omitted["too_many_candidates"] += 1
            elif any(labels[a.catalogue_number] > 1 for a in found):
                omitted["ambiguous_number"] += 1
            else:
                real.append(_Item(slice_dir, p, found, False))
        elif i in anchors and found and p.artwork_id in {a.id for a in found}:
            own = by_id[p.artwork_id].catalogue_number  # type: ignore[index]
            rest = [a for a in found if a.catalogue_number != own]
            if 0 < len(rest) <= max_candidates and all(
                labels[a.catalogue_number] == 1 for a in rest
            ):
                decoys.append(_Item(slice_dir, p, rest, True))
    return real, decoys, omitted


def _passages(slice_dir: Path) -> dict[str, list[str]]:
    """Textes exacts des passages que chaque notice lie directement (comme à l'export)."""
    spans = {sp.id: sp for sp in export.read_jsonl(slice_dir / "spans.jsonl", Span)}
    out: dict[str, list[str]] = {}
    for lk in export.read_jsonl(slice_dir / "links.jsonl", Link):
        if lk.status == LinkStatus.machine_proposed:
            out.setdefault(lk.artwork_id, []).append(spans[lk.span_id].text)
    return out


def build_pack(
    slices: list[Path], out: Path, decoys: int, seed: int, max_candidates: int = MAX_CANDIDATES
) -> dict:
    if decoys < 0 or max_candidates < 1:
        raise ClosedListError("--decoys positif ou nul et --max-candidates positif attendus")
    if len({s.resolve() for s in slices}) != len(slices):
        raise ClosedListError("la même tranche est donnée deux fois")
    real: list[_Item] = []
    pool: list[_Item] = []
    omitted: Counter[str] = Counter()
    for s in slices:
        r, d, o = _slice_items(s, max_candidates)
        real += r
        pool += d
        omitted += o
    if not real:
        raise ClosedListError("aucune planche `unresolved` avec des candidates")
    if len(pool) < decoys:
        raise ClosedListError(f"{len(pool)} pièges possibles seulement, {decoys} demandés")
    rng = random.Random(seed)
    items = real + rng.sample(pool, decoys)
    rng.shuffle(items)

    img_dir = out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    for old in img_dir.glob("u*.jpg"):
        old.unlink()
    passages = {s: _passages(s) for s in slices}
    shown, key = [], []
    for n, it in enumerate(items, 1):
        item = f"u{n:02d}"
        rel = f"img/{item}{Path(it.pair.figure.local_path).suffix}"
        shutil.copyfile(it.slice_dir / it.pair.figure.local_path, out / rel)
        shown.append(
            {
                "item": item,
                "image": rel,
                "candidates": [
                    {
                        "number": a.catalogue_number,
                        "title": a.local_label or a.title,
                        "passages": passages[it.slice_dir].get(a.id, []),
                    }
                    for a in it.candidates
                ],
            }
        )
        row = {
            "item": item,
            "pair_id": it.pair.id,
            "candidate_ids": [a.id for a in it.candidates],
            "numbers": [a.catalogue_number for a in it.candidates],
        }
        key.append(row | ({"decoy": True} if it.decoy else {}))
    export.dump_json(out / "items.json", shown)
    export.dump_json(out / "key.json", key)
    return {
        "items": len(shown),
        "real": len(real),
        "decoys": decoys,
        "decoys_eligible": len(pool),
        "omitted": dict(omitted),
        "out": str(out),
    }


def read_answers(path: Path, key: dict[str, dict]) -> dict[str, str]:
    data = json.loads(path.read_text("utf-8"))
    rows = data.get("items") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ClosedListError(f"{path} : une liste de réponses est attendue")
    out: dict[str, str] = {}
    for r in rows:
        item = r.get("item")
        if item not in key or item in out:
            raise ClosedListError(f"{path} : item inconnu ou en double : {item!r}")
        match = str(r.get("match"))
        if match not in (*key[item]["numbers"], "none", "unsure"):
            raise ClosedListError(
                f"{path} : {item} : match doit être une candidate, none ou unsure : {match!r}"
            )
        out[item] = match
    if missing := sorted(set(key) - set(out)):
        raise ClosedListError(f"{path} : items sans réponse : {', '.join(missing[:5])}")
    return out


def score(key_path: Path, readers: list[Path], out: Path) -> dict:
    if len(readers) != 2 or readers[0].resolve() == readers[1].resolve():
        raise ClosedListError("il faut deux fichiers de lecteurs distincts")
    key = {k["item"]: k for k in json.loads(key_path.read_text("utf-8"))}
    a, b = (read_answers(p, key) for p in readers)
    decoys = [i for i, k in key.items() if k.get("decoy")]
    info = []
    for path, ans in zip(readers, (a, b), strict=True):
        caught = sum(ans[i] == "none" for i in decoys)  # « unsure » : piège non repéré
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
        if k.get("decoy"):
            continue
        # un lecteur écarté : plus deux lectures valables, donc aucun choix
        agreed = not excluded and a[item] == b[item] and a[item] in k["numbers"]
        rows.append(
            {
                "pair_id": k["pair_id"],
                "candidates": k["numbers"],
                "reader_a": a[item],
                "reader_b": b[item],
                "chosen_artwork": k["candidate_ids"][k["numbers"].index(a[item])]
                if agreed
                else None,
                "verdict": "model_suggested" if agreed else "unresolved",
                "mechanism": CLOSED_LIST,
                "status": "model_suggested",
            }
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")

    notes = ["jugement de modèle (model_suggested), pas une validation humaine"]
    if not decoys:
        notes.append("aucun piège dans le paquet : lecteurs non contrôlés")
    notes += [
        f"lecteur écarté (plus de {MAX_MISSED_DECOYS} piège manqué) : {f} ; tous les choix "
        "sont unresolved"
        for f in excluded
    ]
    return {
        "readers": info,
        "items": len(rows),
        "verdicts": dict(Counter(r["verdict"] for r in rows)),
        "notes": notes,
        "out": str(out),
    }
