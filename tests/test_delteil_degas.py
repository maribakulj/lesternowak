"""Second volume de la voie Delteil : tout vient de sa config, sans référentiel (hors ligne).

Les lignes sont des formules courtes ou synthétiques ; aucun accès réseau.
"""

import json

import pytest

from lesternowak import export
from lesternowak import ia_djvu as ia
from lesternowak import ia_numbered as nb
from lesternowak import passage_triage as triage
from lesternowak.models import ArtworkRef, Span
from test_ia_numbered import META, ROOT, djvu_xml

CFG = ROOT / "config/catalogues/delteil-1919-degas.yaml"


def test_build_without_referential_keeps_short_notice_text(tmp_path):
    cfg = nb.load_numbered_config(CFG)
    assert cfg.referential is None
    cfg.first_page, cfg.last_page = 1, 1
    pages = [
        [
            ["1. — LA DANSEUSE"],
            ["(H. 100 millim. L. 80)"],
            ["Eau-forte. Fort rare."],
            ["PIÈCE DOUTEUSE"],
            ["2. — LE CHEVAL"],
            ["Cette pièce est considérée comme douteuse."],
        ]
    ]
    body = djvu_xml(pages)

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    rep = nb.build_numbered_volume(cfg, client, out, root=ROOT)
    assert rep["resolution_E0"] == {"unresolved": 2} and rep["links"] == 2
    assert [a.title for a in export.read_jsonl(out / "artworks.jsonl", ArtworkRef)] == [
        "LA DANSEUSE",
        "LE CHEVAL",
    ]
    texts = [s.text for s in export.read_jsonl(out / "spans.jsonl", Span)]
    assert "Eau-forte. Fort rare." in texts and "PIÈCE DOUTEUSE" not in texts


@pytest.mark.parametrize(
    ("text", "kind", "category"),
    [
        ("VENTE : Untel (1918), 300 fr.", "sales", "provenance_sale"),
        ("5' Etat.", "state", "reference"),
        ("5\" ~ Le visage est retouché. Bibliothèque de l'Université.", "commentary", "states"),
        ("la planche est effacée. Etat reproduit. Collection Untel.", "commentary", "states"),
        ("Cette pièce a été reproduite dans une revue.", "commentary", "reference"),
        ("Un dessin préparatoire en sens inverse existe.", "commentary", "comments"),
        ("Collection de M. Untel.", "commentary", "provenance_sale"),
    ],
)
def test_degas_triage(text, kind, category):
    rules = triage.load_rules(nb.load_numbered_config(CFG).raw["passage_triage"])
    span = Span.model_construct(id="s", text=text, section_label=f"notice 1 · {kind}")
    assert triage.classify(span, rules).category == category
