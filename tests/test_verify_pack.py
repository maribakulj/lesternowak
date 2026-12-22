"""Paquet de vérification : tranches synthétiques, réponses de lecteurs inventées pour le test."""

import json

import pytest

from lesternowak import export, verify_pack
from lesternowak.cli import main
from lesternowak.models import (
    ArtworkRef,
    Evidence,
    ImagePair,
    LinkStatus,
    PageFigure,
    Resolution,
    Span,
)


def make_slice(root, name, n=4):
    d = root / name
    (d / "images").mkdir(parents=True)
    arts, spans, pairs = [], [], []
    for i in range(n):
        aid, sid = f"{name}_a{i}", f"{name}_s{i}"
        arts.append(
            ArtworkRef(
                id=aid,
                catalogue_number=str(i),
                artwork_local_id=aid,
                local_label=f"{i}. — TITRE {name}",
                title="TITRE",
                resolution=Resolution(status="unresolved", reason="test"),
            )
        )
        spans.append(
            Span(
                id=sid,
                asset_id="x",
                section_label="s",
                paragraph_index=0,
                char_start=0,
                char_end=8,
                text=f"Texte  {i}",
                page_refs=[],
            )
        )
        (d / "images" / f"{i}.jpg").write_bytes(f"{name}{i}".encode())
        pairs.append(
            ImagePair(
                id=f"pair_{name}{i}",
                artwork_id=aid,
                figure=PageFigure(
                    view=i,
                    bbox=(0, 0, 1, 1),
                    score=1,
                    source_image_url=f"{name}/{i}",
                    viewer_url="u",
                    local_path=f"images/{i}.jpg",
                ),
                span_ids=[sid],
                evidence=Evidence(mechanism="m", quoted_heading="", explanation=""),
                status=LinkStatus.machine_proposed,
                rights=[],
                run_id="r",
            )
        )
    export.write_jsonl(d / "artworks.jsonl", arts)
    export.write_jsonl(d / "spans.jsonl", spans)
    export.write_jsonl(d / "pairs.jsonl", pairs)
    return d


def load(path):
    return json.loads(path.read_text("utf-8"))


@pytest.mark.parametrize("names", [["A", "B"], ["A"]])
def test_pack_decoys_never_reuse_an_image_of_the_pack(tmp_path, names):
    slices = [make_slice(tmp_path, n) for n in names]
    out = tmp_path / "pack"
    for seed in range(20):
        verify_pack.build_pack(slices, out, sample=2, decoys=2, seed=seed)
        key = load(out / "key.json")["items"]
        items = load(out / "items.json")["items"]
        assert [i["item"] for i in items] == sorted(key) and len(items) == 4
        images = [(out / i["image"]).read_bytes() for i in items]
        assert len(set(images)) == 4
        for it in items:
            k = key[it["item"]]
            src = (out / it["image"]).read_bytes().decode()  # « <volume><rang> »
            assert k["pair_id"] == f"pair_{src}"
            shown = k["shown_artwork"]
            assert it["passages"][0]["text"] == f"Texte  {shown[-1]}"
            if k["kind"] == "real":
                assert shown == f"{src[0]}_a{src[1]}"
            else:
                assert shown != f"{src[0]}_a{src[1]}"
                if len(names) > 1:
                    assert src[0] != shown[0]
    assert "kind" not in (out / "items.json").read_text("utf-8")


def test_pack_refuses_when_no_free_image(tmp_path):
    s = make_slice(tmp_path, "A", n=2)
    with pytest.raises(verify_pack.PackError):
        verify_pack.build_pack([s], tmp_path / "p", sample=2, decoys=1, seed=0)


def answers(path, key, **by_kind):
    rows = [{"item": i, "match": by_kind[k["kind"]]} for i, k in key.items()]
    path.write_text(json.dumps(rows), "utf-8")
    return path


def test_score_verdicts_and_excluded_reader(tmp_path, capsys):
    slices = [make_slice(tmp_path, n) for n in "AB"]
    pack = tmp_path / "pack"
    verify_pack.build_pack(slices, pack, sample=3, decoys=3, seed=1)
    key = load(pack / "key.json")["items"]
    good = answers(tmp_path / "r1.json", key, real="yes", decoy="no")
    doubt = answers(tmp_path / "r2.json", key, real="unsure", decoy="no")
    out = tmp_path / "v.jsonl"
    rep = verify_pack.score(pack / "key.json", [good, doubt], out)
    assert rep["verdicts_real"] == {"unresolved": 3} and rep["verdicts_decoys"] == {"no": 3}
    assert rep["agreement"]["same_match"] == 3
    other = tmp_path / "r3.json"
    other.write_text(good.read_text("utf-8"), "utf-8")
    assert verify_pack.score(pack / "key.json", [good, other], out)["verdicts_real"] == {"yes": 3}

    bad = answers(tmp_path / "r4.json", key, real="yes", decoy="yes")
    args = ["verify-score", "--key", str(pack / "key.json"), "--reader", str(good)]
    assert main([*args, "--reader", str(bad), "--out", str(out)]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [r["excluded"] for r in rep["readers"]] == [False, True]
    assert any("écarté" in n for n in rep["notes"])
    rows = [json.loads(x) for x in out.read_text("utf-8").splitlines()]
    assert {r["verdict"] for r in rows} == {"unresolved"}
    assert {r["status"] for r in rows} == {"model_suggested"}
    assert main([*args, "--out", str(out)]) == 2
