"""Lot I2 : tri des passages par les règles de la config. Phrases inventées pour le test."""

from pathlib import Path

import pytest

from lesternowak import ia_numbered as nb
from lesternowak import passage_triage as triage
from lesternowak.models import Span

CONFIG = Path(__file__).parents[1] / "config/catalogues/delteil-1907-meryon.yaml"
RULES = triage.load_rules(nb.load_numbered_config(CONFIG).raw["passage_triage"])


def span(text, section="commentary"):
    return Span(
        id="spn_x",
        asset_id="a",
        section_label=f"notice 1 · {section}",
        paragraph_index=0,
        char_start=0,
        char_end=len(text),
        text=text,
    )


@pytest.mark.parametrize(
    ("text", "section", "category"),
    [
        ("Cette vue montre un moulin au bord de la rivière.", "commentary", "describes"),
        ("J'ai gravé ce moulin un matin d'hiver.", "commentary", "comments"),
        ("La planche a figuré au Salon de 1900.", "commentary", "comments"),
        ("— Avec la barque, mais sans les roseaux.", "commentary", "states"),
        ("Le ciel reste blanc et le bord est irrégulier.", "state", "states"),
        ("Collection de M. Durand.", "commentary", "provenance_sale"),
        ("VENTES : Martin (1901), 12 fr.", "commentary", "provenance_sale"),
        ("M. Durand a copié ce moulin ; sa co-\npie est petite.", "commentary", "reference"),
        ("fi. j Cl", "commentary", "noise"),
        ("Le moulin appartenait au paysage de son enfance.", "commentary", "unclassified"),
    ],
)
def test_categories(text, section, category):
    got = triage.classify(span(text, section), RULES)
    assert got.category == category
    assert (got.rule == "none") == (category == "unclassified")


def test_no_rules_means_abstention_and_bad_rules_are_refused():
    assert triage.classify(span("Collection de M. Durand."), []).category == "unclassified"
    with pytest.raises(ValueError):
        triage.load_rules([{"name": "x", "category": "autre"}])
    with pytest.raises(ValueError):
        triage.load_rules([{"name": "x", "category": "noise", "patern": "y"}])
