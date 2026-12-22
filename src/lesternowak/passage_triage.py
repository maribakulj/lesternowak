"""Lot I2 : tri des passages d'une paire par règles lues dans la config du volume.

Une règle ne fait que classer un passage existant : aucun texte n'est produit ni modifié. Les
règles sont essayées dans l'ordre, la première qui s'applique l'emporte ; sinon `unclassified`
(abstention). La catégorie dit de quoi parle le passage, pas qu'il est juste.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import get_args

from lesternowak.models import PassageCategory, Span, TriagedPassage


@dataclass(frozen=True)
class TriageRule:
    name: str
    category: str
    pattern: re.Pattern | None = None  # doit être trouvé
    unless: re.Pattern | None = None  # ne doit pas l'être
    section: str | None = None  # fin de `section_label` (« state », « commentary »)
    max_letters: int | None = None  # au plus tant de lettres
    max_letter_share: float | None = None  # part de lettres (hors blancs) strictement inférieure


def load_rules(entries: list[dict] | None) -> list[TriageRule]:
    rules = []
    for d in entries or []:
        unknown = set(d) - set(TriageRule.__annotations__)
        if unknown:
            raise ValueError(f"règle de tri {d.get('name')!r} : clés inconnues {sorted(unknown)}")
        if d["category"] not in get_args(PassageCategory):
            raise ValueError(f"règle de tri {d['name']!r} : catégorie inconnue {d['category']!r}")
        regex = {k: re.compile(d[k]) for k in ("pattern", "unless") if k in d}
        rules.append(TriageRule(**{**d, **regex}))
    return rules


def flatten(text: str) -> str:
    """Vue de recherche seulement : mots coupés recollés, retours à la ligne en espaces."""
    return " ".join(re.sub(r"(?<=\w)-\n(?=\w)", "", text).split())


def classify(span: Span, rules: list[TriageRule]) -> TriagedPassage:
    text = flatten(span.text)
    letters = sum(c.isalpha() for c in text)
    share = letters / max(1, sum(not c.isspace() for c in text))
    for r in rules:
        if (
            (r.section and not span.section_label.endswith(r.section))
            or (r.max_letters is not None and letters > r.max_letters)
            or (r.max_letter_share is not None and share >= r.max_letter_share)
            or (r.pattern and not r.pattern.search(text))
            or (r.unless and r.unless.search(text))
        ):
            continue
        return TriagedPassage(span_id=span.id, category=r.category, rule=r.name)
    return TriagedPassage(span_id=span.id, category="unclassified", rule="none")
