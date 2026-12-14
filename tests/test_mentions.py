"""J2 : mentions et rattachement B1/B2 sur des extraits de Ancient Terracottas (Getty, CC BY)."""

from pathlib import Path

import pytest

from lesternowak.mentions import find_mentions, link_by_mentions, load_lexicon
from lesternowak.models import Evidence, Link, LinkStatus, Relation, Span

LEX = load_lexicon(Path(__file__).parents[1] / "config/aliases/terracottas.yaml")
G1 = ["getty-13144", "getty-13145", "getty-13146"]
GROUP1 = "Group of a Seated Poet (Orpheus?) and Sirens (cats. 1–3)"
GROUP2 = "Group of Heads and Busts from the Taranto Region (cats. 4–23)"


def test_surface_and_offsets_exact():
    t = "One of the primary activities of sirens, attested by the pose of Siren B and the sirens."
    ms = find_mentions(t, LEX)
    assert [(m.surface, m.kind) for m in ms] == [("Siren B", "specific"), ("the sirens", "group")]
    for m in ms:
        assert t[m.char_start : m.char_end] == m.surface
    assert ms[0].artwork_ids == ["getty-13146"]
    assert ms[1].artwork_ids == ["getty-13145", "getty-13146"]


def test_range_cats_4_23_resolved_to_lexicon_works():
    t = "The group of twenty heads and busts (cats. 4–23) that were acquired by the Getty."
    ms = find_mentions(t, LEX)
    assert [m.surface for m in ms] == ["The group", "cats. 4–23"]  # « the group » vise cats. 1–3
    assert ms[1].kind == "group" and ms[1].artwork_ids == ["getty-14442"]
    assert find_mentions("see cats. 1-3.", LEX)[0].artwork_ids == G1


def test_longest_wins_no_overlap():
    ms = find_mentions("The three statues were made; the statues stand.", LEX)
    assert [m.surface for m in ms] == ["The three statues", "the statues"]
    ms = find_mentions("Compare cat. 2 and 76.AD.11.3.", LEX)
    assert [(m.surface, m.kind) for m in ms] == [
        ("cat. 2", "explicit"),
        ("76.AD.11.3", "explicit"),
    ]
    assert find_mentions("cat. 23 and 76.AD.11.12", LEX) == []


def test_weak_orpheus_and_case_rules():
    ms = find_mentions("The seated figure has been identified as Orpheus’s double.", LEX)
    assert [(m.surface, m.kind) for m in ms] == [("seated figure", "specific"), ("Orpheus", "weak")]
    # « siren a » en minuscules (article + nom) n'est pas « Siren A »
    assert find_mentions("provides for the siren a complex profile", LEX) == []


def _span(i, text, section="Group Discussion", group=GROUP1):
    return Span(
        id=f"spn_{section[:1]}{group[:3]}{i}",
        asset_id="a",
        section_label=section,
        paragraph_index=i,
        char_start=0,
        char_end=len(text),
        text=text,
        group_title=group if section.endswith("Discussion") else None,
    )


def _links(span, ids, section_role="unclassified"):
    return [
        Link(
            id=f"lnk_{span.id}_{a}",
            artwork_id=a,
            span_id=span.id,
            role=section_role,
            evidence=[
                Evidence(
                    mechanism="editorial_entry_structure", quoted_heading="x", explanation="E1"
                )
            ],
            status=LinkStatus.machine_proposed,
            rights=[],
            run_id="r0",
        )
        for a in ids
    ]


def _run(texts, mode):
    spans = [_span(i, t) for i, t in enumerate(texts)]
    base = [lk for s in spans for lk in _links(s, G1)]
    out = link_by_mentions(spans, base, LEX, mode)
    return base, out


def _state(out, span_idx):
    return {
        lk.artwork_id: (lk.status, lk.relation)
        for lk in out
        if lk.span_id.endswith(str(span_idx)) and lk.span_id.startswith("spn_G")
    }


def test_b1_explicit_and_specific_only_ids_identical_to_b0():
    texts = ["Siren A is shown. Orpheus is in the group.", "Orpheus appears here."]
    base, out = _run(texts, "b1")
    assert [lk.id for lk in out] == [lk.id for lk in base]
    assert [(lk.span_id, lk.artwork_id) for lk in out] == [
        (lk.span_id, lk.artwork_id) for lk in base
    ]
    m = {(lk.span_id[-1], lk.artwork_id): lk for lk in out}
    assert m[("0", "getty-13145")].status == LinkStatus.machine_proposed
    assert m[("0", "getty-13145")].relation == Relation.about
    assert m[("0", "getty-13145")].evidence[0].mechanism == "alias_mention"
    assert m[("0", "getty-13145")].evidence[0].quoted_heading == "Siren A"
    assert m[("0", "getty-13144")].status == LinkStatus.unresolved  # faible/groupe ignorés en B1
    assert m[("0", "getty-13144")].evidence[0].mechanism == "mention_abstention"
    assert all(lk.status == LinkStatus.unresolved for lk in out if lk.span_id.endswith("1"))


def test_b2_weak_group_continuity_abstention():
    texts = [
        "The seated figure has been identified as Orpheus.",  # about cat. 1
        "He was shown holding a lyre.",  # aucun référent : continuité -> cat. 1
        "He is also known from vases.",  # précédent = E3 : pas de chaînage -> unresolved
        "The sirens also served as decorative motifs.",  # group 2-3
        "In the Classical period, Orpheus was portrayed as a beardless youth.",
        "Orpheus and Siren B appear together.",  # weak + autre œuvre -> seul cat. 3 about
    ]
    _, out = _run(texts, "b2")
    by = {(lk.span_id[-1], lk.artwork_id): lk for lk in out}
    assert by[("0", "getty-13144")].relation == Relation.about
    assert by[("1", "getty-13144")].evidence[0].mechanism == "discourse_continuity"
    assert by[("1", "getty-13144")].evidence[0].quoted_heading == "Group Discussion"
    assert by[("1", "getty-13145")].status == LinkStatus.unresolved
    assert all(by[("2", a)].status == LinkStatus.unresolved for a in G1)
    assert by[("3", "getty-13145")].relation == Relation.group
    assert by[("3", "getty-13145")].evidence[0].mechanism == "group_mention"
    assert by[("3", "getty-13144")].status == LinkStatus.unresolved
    assert by[("4", "getty-13144")].status == LinkStatus.unresolved  # alias faible seul
    assert by[("4", "getty-13144")].evidence[0].mechanism == "mention_abstention"
    assert by[("5", "getty-13146")].relation == Relation.about
    assert by[("5", "getty-13144")].status == LinkStatus.unresolved
    assert all(lk.status != LinkStatus.validated for lk in out)


def test_b2_group_does_not_override_about_and_cats_range():
    t = "The sirens (cats. 2–3) differ; Siren A is taller."
    _, out = _run([t], "b2")
    by = {lk.artwork_id: lk for lk in out}
    assert by["getty-13145"].relation == Relation.about
    assert by["getty-13146"].relation == Relation.group
    assert by["getty-13144"].status == LinkStatus.unresolved


def test_description_links_untouched_and_other_group():
    d = _span(0, "Siren A stands.", section="Description")
    g = _span(0, "The group of twenty heads and busts (cats. 4–23) was acquired.", group=GROUP2)
    base = _links(d, ["getty-13145"], "visual_description") + _links(g, ["getty-14442"])
    out = link_by_mentions([d, g], base, LEX, "b2")
    assert out[0] == base[0] and out[0].relation is None
    assert out[1].id == base[1].id and out[1].relation == Relation.group


def test_bad_mode():
    with pytest.raises(ValueError):
        link_by_mentions([], [], LEX, "b3")
