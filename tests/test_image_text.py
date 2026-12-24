"""Logique de mesure du modèle image-texte, avec un scoreur factice (sans torch ni poids)."""

import json
import subprocess
import sys

import numpy as np

from lesternowak import image_text as it


class FakeScorer:
    """L'image nommée `<k>.jpg` et tout texte commençant par `T<k>` partagent le même axe."""

    def embed_images(self, paths):
        return np.eye(20)[[int(p.stem) for p in paths]]

    def embed_texts(self, texts):
        return np.eye(20)[[int(t.split()[0][1:]) for t in texts]]


def _case(k, target, kind="yes"):
    cands = [f"a{target}", *(f"a{i}" for i in range(12, 15) if i != target)]
    texts = [f"T{c[1:]}" for c in cands]
    return it.Case(
        "Hurll",
        f"v{k % 2}",
        f"p{k}",
        it.Path(f"{k}.jpg"),
        cands[0],
        cands,
        {v: texts for v in it.VARIANTS},
        kind,
    )


def test_evaluate_ranking_and_triage():
    cases = [_case(1, 1), _case(2, 2), _case(3, 4), _case(5, 6, "no_decoy"), _case(7, 7, "closed")]
    report, rows = it.evaluate(cases, FakeScorer())
    ranking = report["variants"]["title"]["Hurll"]["ranking"]
    # p3 : l'image 3 ne ressemble à aucune candidate (égalité partout, comptée contre la cible)
    assert ranking["yes"] == 3
    assert ranking["top1"] == round(2 / 3, 3)
    assert ranking["at_max_error"]["accepted"] == 2
    assert ranking["at_max_error"]["coverage"] == round(2 / 3, 3)
    assert ranking["at_max_error"]["no_passing"]["no_decoy"] == {"total": 1, "pass": 0}
    assert report["variants"]["title"]["Hurll"]["closed_list"]["same_notice"] == 1
    assert len(rows) == 2 * len(cases)


def test_threshold_and_margin():
    top = [(0.9, True), (0.5, False), (0.5, True), (0.1, True)]
    assert it.best_threshold(top, 0.0) == 0.9
    assert it.best_threshold(top, 0.3) == 0.1
    assert it.best_threshold([(0.2, False)], 0.01) is None
    assert it.at_threshold(top, None)["accepted"] == 0
    assert it.margin(np.array([0.4, 0.1, 0.3]), 0) == np.float64(0.4) - np.float64(0.3)
    assert it.rank(np.array([0.3, 0.3]), 0) == 2


def test_read_reference(tmp_path):
    def write(name, *rows):
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")

    row = {"pair_id": "p", "shown_artwork": "a", "kind": "real", "verdict": "yes"}
    write("x-opus.jsonl", row, row | {"pair_id": "q"})
    write("y-sonnet.jsonl", row | {"pair_id": "q", "verdict": "no"})
    write("z-closed-list-opus.jsonl", {"pair_id": "r", "chosen_artwork": None})
    verdicts, closed = it.read_reference(tmp_path)
    assert list(verdicts) == [("p", "a")]  # q : lectures contradictoires
    assert closed == []


def test_other_families_are_not_read(tmp_path):
    held_out = tmp_path / "durrieu-benoit-1903"
    held_out.mkdir()
    (held_out / "pairs.jsonl").write_text("illisible", "utf-8")
    assert it.load_volumes([held_out]) == []


def test_import_needs_no_torch():
    code = "import sys, lesternowak.image_text, lesternowak.cli; assert 'torch' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)
