"""Export des paires : tranche, fiche de droits et djvu.xml synthétiques."""

import hashlib
import json
from datetime import UTC, datetime

import pytest
import yaml

from lesternowak import export, export_pairs
from lesternowak.ia_djvu import TEXT_ACTIONS, parse_djvu
from lesternowak.ia_numbered import IMAGE_ACTIONS
from lesternowak.models import (
    ArtworkRef,
    Decision,
    Evidence,
    ImagePair,
    LinkStatus,
    PageFigure,
    PageRef,
    RightsDecision,
    Run,
    Span,
)

AT = datetime(2026, 1, 1, tzinfo=UTC)
DJVU = (
    b'<DjVuXML><BODY><OBJECT width="100" height="100"><PARAGRAPH><LINE>'
    b'<WORD coords="1,10,20,1">Texte</WORD><WORD coords="21,10,40,1">fictif</WORD>'
    b"</LINE></PARAGRAPH></OBJECT></BODY></DjVuXML>"
)


def rights(asset, actions):
    return [
        RightsDecision(
            asset=asset, action=a, decision="allow", basis="b", evidence_url="u", checked_at=AT
        )
        for a in actions
    ]


def make(root, text_status="yes", image_status="yes", span_text=None):
    """Tranche de quatre paires : p0 proposée, p1 unresolved, p2 sans passage, p3 proposée."""
    (root / "config" / "catalogues").mkdir(parents=True)
    (root / "config" / "catalogues" / "vol.yaml").write_text(
        yaml.safe_dump({"id": "vol", "identifier": "ident", "rights_sheet": "sheet.yaml"})
    )
    sheet = {
        "id": "vol",
        "title": "Volume fictif",
        "creator": "Personne",
        "date": "1900",
        "url": "https://example.org/v",
        "pd_status": text_status,
        "pd_basis": "base texte",
        "book_images": {"pd_status": image_status, "pd_basis": "base image"},
    }
    (root / "sheet.yaml").write_text(yaml.safe_dump({"volumes": [sheet]}))
    (root / "cache" / "ident").mkdir(parents=True)
    (root / "cache" / "ident" / "djvu.xml").write_bytes(DJVU)
    text = parse_djvu(DJVU)[0].text

    d = root / "slice"
    (d / "images").mkdir(parents=True)
    span = Span(
        id="s1",
        asset_id="x",
        section_label="s",
        paragraph_index=0,
        char_start=0,
        char_end=len(text),
        text=span_text or text,
        page_refs=[PageRef(view=1)],
    )
    export.write_jsonl(d / "spans.jsonl", [span])
    export.write_jsonl(d / "artworks.jsonl", [ArtworkRef(id="a", title="TITRE")])
    export.write_jsonl(d / "rights.jsonl", rights("text", TEXT_ACTIONS))
    run = Run(
        id="r",
        code_version="v",
        started_at=AT,
        params={"catalogue": "vol", "djvu_sha256": hashlib.sha256(DJVU).hexdigest()},
    )
    export.write_jsonl(d / "pairs_runs.jsonl", [run])
    pairs = []
    for i in range(4):
        (d / "images" / f"pair_{i}.jpg").write_bytes(b"img")
        pairs.append(
            ImagePair(
                id=f"pair_{i}",
                artwork_id="a",
                figure=PageFigure(
                    view=1,
                    bbox=(0, 0, 1, 1),
                    score=1,
                    source_image_url="https://example.org/i",
                    viewer_url="https://example.org/p",
                    local_path=f"images/pair_{i}.jpg",
                ),
                span_ids=[] if i == 2 else ["s1"],
                evidence=Evidence(mechanism="m", quoted_heading="h", explanation="e"),
                status=LinkStatus.unresolved if i == 1 else LinkStatus.machine_proposed,
                rights=rights("images", IMAGE_ACTIONS),
                run_id="r",
            )
        )
    export.write_jsonl(d / "pairs.jsonl", pairs)
    return d


def verdict_file(root, rows, name="v.jsonl"):
    path = root / name
    path.write_text(
        "".join(
            json.dumps(
                {
                    "pair_id": pid,
                    "shown_artwork": art,
                    "kind": kind,
                    "verdict": v,
                    "reader_a": v,
                    "reader_b": v,
                }
            )
            + "\n"
            for pid, art, kind, v in rows
        )
    )
    return path


def run(root, d, verdicts=()):
    out = root / "out"
    report = export_pairs.export_pairs([d], list(verdicts), out, root / "cache", root)
    lines = (out / "pairs.jsonl").read_text().splitlines()
    return report, [json.loads(x) for x in lines], out


def test_exclusions_are_counted(tmp_path):
    d = make(tmp_path)
    v = verdict_file(tmp_path, [("pair_3", "a", "real", "no"), ("pair_0", "b", "decoy", "no")])
    report, records, out = run(tmp_path, d, [v])
    assert [r["pair_id"] for r in records] == ["pair_0"]
    assert report["excluded"] == {
        "unresolved": 1,
        "judged_no": 1,
        "no_passage": 1,
        "text_tdm_not_allow": 0,
        "image_tdm_not_allow": 0,
    }
    assert [p.name for p in (out / "images").iterdir()] == ["pair_0.jpg"]
    assert records[0]["passages"][0]["text"] == "Texte fictif"
    assert "pas un gold" in (out / "DATA_CARD.md").read_text()


def test_status_is_never_validated(tmp_path):
    d = make(tmp_path)
    # verdict sur une autre œuvre : ignoré
    v = verdict_file(tmp_path, [("pair_0", "a", "real", "yes"), ("pair_3", "old", "real", "yes")])
    _, records, _ = run(tmp_path, d, [v])
    assert [r["link_status"] for r in records] == ["model_suggested_yes", "machine_proposed"]
    w = verdict_file(tmp_path, [("pair_0", "a", "real", "unresolved")], "w.jsonl")
    _, records, _ = run(tmp_path, d, [v, w])
    assert records[0]["link_status"] == "model_unresolved"
    bad = verdict_file(tmp_path, [("pair_0", "a", "real", "validated")], "x.jsonl")
    with pytest.raises(export_pairs.ExportError):
        run(tmp_path, d, [bad])


@pytest.mark.parametrize(
    "text_status,image_status,reason",
    [("unknown", "yes", "text_tdm_not_allow"), ("yes", "unknown", "image_tdm_not_allow")],
)
def test_unknown_in_sheet_overrides_recorded_allow(tmp_path, text_status, image_status, reason):
    d = make(tmp_path, text_status, image_status)
    report, records, _ = run(tmp_path, d)
    assert records == []
    assert report["excluded"][reason] == 2


def test_recorded_unknown_stays_unknown(tmp_path):
    d = make(tmp_path)
    recorded = rights("text", TEXT_ACTIONS)
    for r in recorded:
        if r.action == "training":
            r.decision = Decision.unknown
    export.write_jsonl(d / "rights.jsonl", recorded)
    _, records, _ = run(tmp_path, d)
    assert records[0]["rights"]["text"]["training"]["decision"] == "unknown"


def test_altered_quote_is_refused(tmp_path):
    d = make(tmp_path, span_text="Texte inventé")
    with pytest.raises(export_pairs.ExportError, match="texte extrait"):
        run(tmp_path, d)
