"""Liste fermée : paquet et notation sur une tranche synthétique, puis lecture par l'export."""

import json

import pytest

from lesternowak import closed_list, export
from lesternowak.cli import main
from lesternowak.ia_numbered import IMAGE_ACTIONS
from lesternowak.models import (
    ArtworkRef,
    Evidence,
    ImagePair,
    Link,
    LinkStatus,
    PageFigure,
)
from test_export_pairs import make, rights, run


def setup(root):
    """Planches lues 1, 3, 5 ; non lues entre 1 et 3 et entre 3 et 5, puis une après la dernière."""
    d = make(root)
    arts = [
        ArtworkRef(id=f"a{n}", catalogue_number=str(n), title=f"T{n}", local_label=f"{n}. T{n}")
        for n in range(1, 6)
    ]
    export.write_jsonl(d / "artworks.jsonl", arts)
    links = [
        Link(
            id=f"l{a.id}",
            artwork_id=a.id,
            span_id="s1",
            role="unclassified",
            evidence=[Evidence(mechanism="m", quoted_heading="h", explanation="e")],
            status=LinkStatus.machine_proposed,
            rights=[],
            run_id="r",
        )
        for a in arts
    ]
    export.write_jsonl(d / "links.jsonl", links)
    pairs = []
    for i, art in enumerate(["a1", None, "a3", None, "a5", None]):
        (d / "images" / f"pair_{i}.jpg").write_bytes(b"img%d" % i)
        pairs.append(
            ImagePair(
                id=f"pair_{i}",
                artwork_id=art,
                figure=PageFigure(
                    view=1,
                    bbox=(0, 0, 1, 1),
                    score=1,
                    source_image_url="https://example.org/i",
                    viewer_url="https://example.org/p",
                    local_path=f"images/pair_{i}.jpg",
                ),
                span_ids=["s1"] if art else [],
                evidence=Evidence(mechanism="m", quoted_heading="h", explanation="e"),
                status=LinkStatus.machine_proposed if art else LinkStatus.unresolved,
                rights=rights("images", IMAGE_ACTIONS),
                run_id="r",
            )
        )
    export.write_jsonl(d / "pairs.jsonl", pairs)
    return d


def load(path):
    return json.loads(path.read_text("utf-8"))


def answers(path, key, real, decoy="none"):
    """`real` : réponse par pair_id ; les pièges reçoivent `decoy`."""
    rows = [
        {"item": k["item"], "match": decoy if k.get("decoy") else real[k["pair_id"]]} for k in key
    ]
    path.write_text(json.dumps(rows), "utf-8")
    return path


def test_pack_candidates_and_decoy(tmp_path):
    d = setup(tmp_path)
    out = tmp_path / "pack"
    rep = closed_list.build_pack([d], out, decoys=1, seed=3)
    assert (rep["real"], rep["decoys"], rep["omitted"]) == (2, 1, {"not_framed": 1})
    items, key = load(out / "items.json"), load(out / "key.json")
    assert all(set(i) == {"item", "image", "candidates"} for i in items)
    by_pair = {k["pair_id"]: k for k in key if not k.get("decoy")}
    assert by_pair["pair_1"]["numbers"] == ["2"] and by_pair["pair_3"]["numbers"] == ["4"]
    # seul piège possible : la planche 3, entre 1 et 5, sans sa propre notice
    (trap,) = [k for k in key if k.get("decoy")]
    assert trap["pair_id"] == "pair_2" and trap["numbers"] == ["2", "4"]
    shown = items[[i["item"] for i in items].index(trap["item"])]
    assert shown["candidates"][0] == {"number": "2", "title": "2. T2", "passages": ["Texte fictif"]}
    assert (out / shown["image"]).read_bytes() == b"img2"


def test_pack_omits_long_lists_and_refuses_missing_decoys(tmp_path):
    d = setup(tmp_path)
    with pytest.raises(closed_list.ClosedListError, match="pièges possibles"):
        closed_list.build_pack([d], tmp_path / "p", decoys=2, seed=0)
    pairs = export.read_jsonl(d / "pairs.jsonl", ImagePair)
    pairs[2] = pairs[2].model_copy(update={"artwork_id": None, "status": LinkStatus.unresolved})
    export.write_jsonl(d / "pairs.jsonl", pairs)
    with pytest.raises(closed_list.ClosedListError, match="aucune planche"):
        closed_list.build_pack([d], tmp_path / "p", decoys=0, seed=0, max_candidates=2)


def test_score_output_is_accepted_by_export(tmp_path, capsys):
    d = setup(tmp_path)
    out = tmp_path / "pack"
    pack = ["closed-list-pack", "--slices", str(d), "--out", str(out)]
    assert main([*pack, "--decoys", "1", "--seed", "1"]) == 0
    key = load(out / "key.json")
    a = answers(tmp_path / "a.json", key, {"pair_1": "2", "pair_3": "4"})
    b = answers(tmp_path / "b.json", key, {"pair_1": "2", "pair_3": "unsure"})
    f = tmp_path / "closed.jsonl"
    capsys.readouterr()
    args = ["closed-list-score", "--key", str(out / "key.json"), "--out", str(f)]
    assert main([*args, "--reader", str(a), "--reader", str(b)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["verdicts"] == {"model_suggested": 1, "unresolved": 1}
    rows = {r["pair_id"]: r for r in map(json.loads, f.read_text().splitlines())}
    assert set(rows) == {"pair_1", "pair_3"}
    assert rows["pair_1"]["chosen_artwork"] == "a2" and rows["pair_3"]["chosen_artwork"] is None
    _, records, _ = run(tmp_path, d, closed=[f])
    got = {r["pair_id"]: r for r in records}
    assert got["pair_1"]["link_status"] == "model_suggested_closed_list"
    assert "pair_3" not in got


def test_reader_missing_decoys_is_excluded(tmp_path):
    d = setup(tmp_path)
    out = tmp_path / "pack"
    closed_list.build_pack([d], out, decoys=1, seed=1)
    key = load(out / "key.json")
    # deux pièges : le même dupliqué sous un autre nom d'item
    key.append(next(k for k in key if k.get("decoy")) | {"item": "u99"})
    export.dump_json(out / "key.json", key)
    real = {"pair_1": "2", "pair_3": "4"}
    a = answers(tmp_path / "a.json", key, real)
    b = answers(tmp_path / "b.json", key, real, decoy="unsure")
    rep = closed_list.score(out / "key.json", [a, b], tmp_path / "c.jsonl")
    assert [r["excluded"] for r in rep["readers"]] == [False, True]
    assert rep["verdicts"] == {"unresolved": 2}
    with pytest.raises(closed_list.ClosedListError, match="candidate"):
        closed_list.score(
            out / "key.json", [a, answers(tmp_path / "x.json", key, real, "9")], tmp_path / "d"
        )
