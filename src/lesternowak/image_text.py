"""Mesure d'un modèle image-texte local contre les verdicts de lecteurs existants.

Le modèle ne produit qu'un score (similarité image ↔ titre et passages exacts de la notice) :
aucun texte, aucune preuve, aucun statut ; l'export n'en dépend pas. La référence est faite des
verdicts `model_suggested` de lecteurs modèles, pas d'une validation humaine. `torch` et
`transformers` (groupe facultatif `vision`) ne sont importés que par `SiglipScorer`.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from lesternowak import export
from lesternowak.closed_list import _passages
from lesternowak.models import ArtworkRef, ImagePair

MODEL_ID = "google/siglip-base-patch16-256-multilingual"  # Apache-2.0 (fiche du modèle)
REVISION = "8952a4eafcde3cb7ab46b1dd629b33f8784ca9c6"
NEIGHBOURS = 10
MAX_ERROR = 0.01
FAMILIES = {  # préfixe du dossier de tranche -> famille de volumes
    "doucet": "ventes (Doucet, Rouart)",
    "rouart": "ventes (Doucet, Rouart)",
    "hurll": "Hurll",
    "hill": "Hill",
    "delteil": "Delteil",
}
VARIANTS = ("title_passage", "title")


class EvalError(ValueError):
    pass


class Scorer(Protocol):
    """Vecteurs unitaires : le score d'une image et d'un texte est leur produit scalaire."""

    def embed_images(self, paths: Sequence[Path]) -> np.ndarray: ...

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray: ...


def family_of(slice_dir: Path) -> str | None:
    return FAMILIES.get(slice_dir.name.split("-")[0])


@dataclass
class Volume:
    path: Path
    family: str
    pairs: dict[str, ImagePair]
    order: list[str]  # notices montrables, dans l'ordre du catalogue
    artworks: dict[str, ArtworkRef]
    passages: dict[str, list[str]] = field(default_factory=dict)

    def text(self, art_id: str, variant: str) -> str:
        parts = [self.artworks[art_id].title]
        if variant == "title_passage":
            parts += self.passages.get(art_id, [])
        return " ".join(" ".join(p.split()) for p in parts if p.strip())

    def neighbours(self, art_id: str, n: int = NEIGHBOURS) -> list[str]:
        """Les `n` notices les plus proches dans l'ordre du volume (décalées aux bords)."""
        i = self.order.index(art_id)
        start = max(0, min(i - n // 2, len(self.order) - n - 1))
        return [a for a in self.order[start : start + n + 1] if a != art_id]


def load_volumes(slices: Sequence[Path]) -> list[Volume]:
    """Charge les seules familles mesurées ; toute autre tranche est ignorée sans être lue."""
    out = []
    for s in slices:
        family = family_of(s)
        if family is None or not (s / "pairs.jsonl").exists():
            continue
        artworks = {a.id: a for a in export.read_jsonl(s / "artworks.jsonl", ArtworkRef)}
        passages = _passages(s)
        out.append(
            Volume(
                s,
                family,
                {p.id: p for p in export.read_jsonl(s / "pairs.jsonl", ImagePair)},
                [i for i, a in artworks.items() if a.title.strip() or passages.get(i)],
                artworks,
                passages,
            )
        )
    return out


def read_reference(reports: Path) -> tuple[dict[tuple[str, str], dict], list[dict]]:
    """(verdicts yes/no par (pair_id, notice montrée), items décidés en liste fermée)."""
    seen: dict[tuple[str, str], list[dict]] = {}
    closed: dict[str, dict] = {}
    for path in sorted(reports.glob("*.jsonl")):
        if not path.stem.endswith(("-opus", "-sonnet")):
            continue
        for line in path.read_text("utf-8").splitlines():
            row = json.loads(line)
            if "closed-list" in path.stem:
                if row.get("chosen_artwork"):
                    closed[row["pair_id"]] = row
            elif "shown_artwork" in row:
                seen.setdefault((row["pair_id"], row["shown_artwork"]), []).append(row)
    verdicts = {}
    for key, rows in seen.items():
        found = {r["verdict"] for r in rows}
        if found in ({"yes"}, {"no"}):  # lectures contradictoires : aucune référence
            verdicts[key] = {"verdict": found.pop(), "kind": rows[0]["kind"]}
    return verdicts, list(closed.values())


@dataclass
class Case:
    """Une image et ses notices candidates ; `target` est la notice dont on parle."""

    family: str
    volume: str
    pair_id: str
    image: Path
    target: str
    candidates: list[str]  # contient `target`
    texts: dict[str, list[str]]  # variante -> textes, dans l'ordre des candidates
    kind: str  # yes | no_real | no_decoy | closed


def build_cases(
    volumes: Sequence[Volume], verdicts: dict, closed: Sequence[dict]
) -> tuple[list[Case], Counter]:
    where_pair = {pid: v for v in volumes for pid in v.pairs}
    where_art = {a: v for v in volumes for a in v.order}
    cases: list[Case] = []
    skipped: Counter[str] = Counter()

    def add(pair_id: str, target: str, kind: str, notices: Volume, cands: list[str]) -> None:
        home = where_pair[pair_id]
        image = home.path / home.pairs[pair_id].figure.local_path
        if not image.exists():
            skipped["image_missing"] += 1
            return
        texts = {v: [notices.text(c, v) for c in cands] for v in VARIANTS}
        cases.append(
            Case(notices.family, notices.path.name, pair_id, image, target, cands, texts, kind)
        )

    for (pair_id, art), row in sorted(verdicts.items()):
        home = where_pair.get(pair_id)
        notices = home if home and art in home.order else where_art.get(art)
        if home is None or notices is None:
            skipped["pair_or_notice_not_found"] += 1
            continue
        kind = "yes" if row["verdict"] == "yes" else f"no_{row['kind']}"
        add(pair_id, art, kind, notices, [art, *notices.neighbours(art)])

    for row in closed:
        home = where_pair.get(row["pair_id"])
        if home is None:
            skipped["closed_pair_not_found"] += 1
            continue
        by_number = {home.artworks[a].catalogue_number: a for a in home.order}
        cands = [by_number[n] for n in row["candidates"] if n in by_number]
        if row["chosen_artwork"] not in cands or len(cands) != len(row["candidates"]):
            skipped["closed_candidates_not_found"] += 1
            continue
        add(row["pair_id"], row["chosen_artwork"], "closed", home, cands)
    return cases, skipped


def margin(scores: np.ndarray, proposed: int) -> float:
    """Score de la notice proposée moins le meilleur score des autres candidates."""
    others = np.delete(scores, proposed)
    return float(scores[proposed] - others.max()) if others.size else float("inf")


def rank(scores: np.ndarray, target: int) -> int:
    """Rang de la cible, à partir de 1 ; une égalité compte contre elle."""
    return int((scores >= scores[target]).sum())


def curve(top: Sequence[tuple[float, bool]]) -> list[tuple[float, int, int]]:
    """(seuil, acceptées, fausses) pour chaque seuil possible sur la marge de la première."""
    out: list[tuple[float, int, int]] = []
    wrong = 0
    ordered = sorted(top, reverse=True)
    for accepted, (m, ok) in enumerate(ordered, 1):
        wrong += not ok
        if accepted == len(ordered) or ordered[accepted][0] != m:
            out.append((m, accepted, wrong))
    return out


def best_threshold(top: Sequence[tuple[float, bool]], max_error: float) -> float | None:
    """Plus petit seuil (couverture la plus grande) dont l'erreur reste ≤ `max_error`."""
    good = [(acc, t) for t, acc, wrong in curve(top) if wrong / acc <= max_error]
    return max(good)[1] if good else None


def at_threshold(top: Sequence[tuple[float, bool]], t: float | None) -> dict:
    kept = [ok for m, ok in top if t is not None and m >= t]
    wrong = len(kept) - sum(kept)
    return {
        "threshold": None if t is None else round(t, 5),
        "accepted": len(kept),
        "wrong": wrong,
        # part des paires justes acceptées sans relecture
        "coverage": round(sum(kept) / len(top), 3) if top else None,
        "error": round(wrong / len(kept), 4) if kept else None,
    }


def _ranking(results: Sequence[tuple[Case, np.ndarray]]) -> dict:
    """Mesures a et b d'une famille, pour les paires jugées `yes` et `no`."""
    yes = [(c, s) for c, s in results if c.kind == "yes"]
    if not yes:
        return {"yes": 0}
    ranks, top, by_volume = [], [], {}
    for c, s in yes:
        i = c.candidates.index(c.target)
        ranks.append(rank(s, i))
        others = np.where(np.arange(len(s)) == i, -np.inf, s)
        best = i if ranks[-1] == 1 else int(others.argmax())
        item = (margin(s, best), best == i)
        top.append(item)
        by_volume.setdefault(c.volume, []).append(item)

    t = best_threshold(top, MAX_ERROR)
    nos = {
        kind: [margin(s, c.candidates.index(c.target)) for c, s in results if c.kind == kind]
        for kind in ("no_real", "no_decoy")
    }

    def passing(limit: float | None) -> dict:
        return {
            k: {"total": len(v), "pass": sum(limit is not None and m >= limit for m in v)}
            for k, v in nos.items()
        }

    # seuil choisi sur les autres volumes puis appliqué au volume laissé de côté
    held_accepted = held_wrong = held_yes = 0
    if len(by_volume) > 1:
        for name, items in by_volume.items():
            others = [x for other, rows in by_volume.items() if other != name for x in rows]
            res = at_threshold(items, best_threshold(others, MAX_ERROR))
            held_accepted += res["accepted"]
            held_wrong += res["wrong"]
            held_yes += len(items)

    n = len(yes)
    points = [0.0, *(float(np.quantile([m for m, _ in top], q)) for q in (0.25, 0.5, 0.75, 0.9))]
    return {
        "yes": n,
        "volumes": len(by_volume),
        "candidates_mean": round(float(np.mean([len(c.candidates) for c, _ in yes])), 1),
        "chance_top1": round(float(np.mean([1 / len(c.candidates) for c, _ in yes])), 3),
        "top1": round(sum(r == 1 for r in ranks) / n, 3),
        "top3": round(sum(r <= 3 for r in ranks) / n, 3),
        "curve": [at_threshold(top, p) for p in points],
        "at_max_error": at_threshold(top, t) | {"no_passing": passing(t)},
        "zero_error": at_threshold(top, best_threshold(top, 0.0)),
        "no_passing_margin_0": passing(0.0),
        "leave_one_volume_out": {
            "accepted": held_accepted,
            "wrong": held_wrong,
            "coverage": round((held_accepted - held_wrong) / held_yes, 3),
            "error": round(held_wrong / held_accepted, 4) if held_accepted else None,
        }
        if held_yes
        else None,
    }


def _closed(results: Sequence[tuple[Case, np.ndarray]]) -> dict:
    """Mesure c : le modèle choisit-il la notice des lecteurs en liste fermée ?"""
    rows = [(c, s) for c, s in results if c.kind == "closed"]
    real = [(c, s) for c, s in rows if len(c.candidates) > 1]
    same = [rank(s, c.candidates.index(c.target)) == 1 for c, s in real]
    return {
        "items": len(rows),
        "single_candidate": len(rows) - len(real),
        "compared": len(real),
        "same_notice": sum(same),
        "share": round(sum(same) / len(real), 3) if real else None,
        "chance": round(float(np.mean([1 / len(c.candidates) for c, _ in real])), 3)
        if real
        else None,
    }


def evaluate(cases: Sequence[Case], scorer: Scorer) -> tuple[dict, list[dict]]:
    images = sorted({c.image for c in cases})
    texts = sorted({t for c in cases for v in VARIANTS for t in c.texts[v]})
    if not images:
        raise EvalError("aucun cas à mesurer")
    start = time.perf_counter()
    image_vectors = scorer.embed_images(images)
    image_seconds = time.perf_counter() - start
    start = time.perf_counter()
    text_vectors = scorer.embed_texts(texts)
    text_seconds = time.perf_counter() - start
    image_at = {p: i for i, p in enumerate(images)}
    text_at = {t: i for i, t in enumerate(texts)}

    report: dict = {
        "timing": {
            "images": len(images),
            "seconds_per_image": round(image_seconds / len(images), 3),
            "texts": len(texts),
            "seconds_per_text": round(text_seconds / len(texts), 4),
        },
        "variants": {},
    }
    rows: list[dict] = []
    for variant in VARIANTS:
        results: dict[str, list[tuple[Case, np.ndarray]]] = {}
        for c in cases:
            idx = [text_at[t] for t in c.texts[variant]]
            scores = text_vectors[idx] @ image_vectors[image_at[c.image]]
            results.setdefault(c.family, []).append((c, scores))
            rows.append(
                {
                    "variant": variant,
                    "family": c.family,
                    "volume": c.volume,
                    "pair_id": c.pair_id,
                    "kind": c.kind,
                    "target": c.target,
                    "candidates": c.candidates,
                    "scores": [round(float(x), 5) for x in scores],
                }
            )
        results["toutes familles"] = [r for rs in list(results.values()) for r in rs]
        report["variants"][variant] = {
            f: {"ranking": _ranking(rs), "closed_list": _closed(rs)} for f, rs in results.items()
        }
    return report, rows


class SiglipScorer:
    """SigLIP sur CPU ; poids lus dans `model_dir` (téléchargés une fois, révision figée)."""

    def __init__(self, model_dir: Path, batch: int = 8, threads: int = 4) -> None:
        try:
            import torch
            from huggingface_hub import snapshot_download
            from transformers import AutoModel, AutoProcessor
        except ImportError as e:
            raise EvalError(f"groupe facultatif absent (`uv sync --group vision`) : {e}") from e
        torch.set_num_threads(threads)
        path = snapshot_download(
            MODEL_ID,
            revision=REVISION,
            cache_dir=model_dir,
            allow_patterns=["*.json", "*.safetensors", "*.model"],
        )
        self._torch = torch
        self._batch = batch
        self._processor = AutoProcessor.from_pretrained(path)
        self._model = AutoModel.from_pretrained(path).eval()

    def _unit(self, features) -> np.ndarray:
        x = getattr(features, "pooler_output", features)  # transformers 4 : tenseur ; 5 : objet
        return (x / x.norm(dim=-1, keepdim=True)).numpy()

    def embed_images(self, paths: Sequence[Path]) -> np.ndarray:
        from PIL import Image

        out = []
        for i in range(0, len(paths), self._batch):
            images = [Image.open(p).convert("RGB") for p in paths[i : i + self._batch]]
            inputs = self._processor(images=images, return_tensors="pt")
            with self._torch.inference_mode():
                out.append(self._unit(self._model.get_image_features(**inputs)))
        return np.concatenate(out)

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), self._batch):
            # SigLIP a été entraîné avec un remplissage à longueur fixe (64 jetons)
            inputs = self._processor(
                text=list(texts[i : i + self._batch]),
                padding="max_length",
                truncation=True,
                max_length=64,
                return_tensors="pt",
            )
            with self._torch.inference_mode():
                out.append(self._unit(self._model.get_text_features(**inputs)))
        return np.concatenate(out)


def run(slices: Sequence[Path], reports: Path, out: Path, scorer: Scorer) -> dict:
    volumes = load_volumes(slices)
    verdicts, closed = read_reference(reports)
    cases, skipped = build_cases(volumes, verdicts, closed)
    report, rows = evaluate(cases, scorer)
    report = {
        "model": MODEL_ID,
        "revision": REVISION,
        "reference": "verdicts de lecteurs modèles (model_suggested), pas un gold humain",
        "cases": dict(Counter(c.kind for c in cases)),
        "skipped": dict(skipped),
    } | report
    out.mkdir(parents=True, exist_ok=True)
    export.dump_json(out / "report.json", report)
    (out / "scores.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    return report
