from pathlib import Path

from lesternowak import image_text_vlm as v
from lesternowak.image_text import Case

CANDIDATES = [
    {"number": "12", "title": "Le Parc", "passages": ["Un escalier."]},
    {"number": "13", "title": "La Source", "passages": []},
]


def test_parse_answer_is_strict():
    allowed = v.closed_allowed(CANDIDATES)
    assert allowed == ["12", "13", "none", "unsure"]
    assert v.parse_answer(" 13\n", allowed) == "13"
    for text in ("13.", "le 13", "14", "None", ""):
        assert v.parse_answer(text, allowed) == "unsure"


def test_trie_only_allows_listed_answers():
    sequences = [[1, 2], [1, 3], [4]]
    assert v.trie_next(sequences, [], eos=0) == [1, 4]
    assert v.trie_next(sequences, [1], eos=0) == [2, 3]
    assert v.trie_next(sequences, [4], eos=0) == [0]
    assert v.trie_next(sequences, [1, 2], eos=0) == [0]


def test_closed_prompt_copies_notices():
    prompt = v.closed_prompt(CANDIDATES)
    assert "Un escalier." in prompt and "12, 13, none ou unsure" in prompt


def _case(n: int, family: str, kind: str) -> Case:
    return Case(family, "vol", f"p{n}", Path("x.jpg"), "a", ["a"], {}, kind)


def test_sample_order_closed_first_then_alternates_strata():
    cases = [_case(i, "A", "yes") for i in range(5)]
    cases += [_case(i + 5, "B", "yes") for i in range(2)] + [_case(9, "A", "closed")]
    order = v.sample_order(cases, seed=1)
    assert order[0].kind == "closed"
    assert [c.family for c in order[1:5]] == ["A", "B", "A", "B"]
    assert sorted(c.pair_id for c in order) == sorted(c.pair_id for c in cases)


def test_pair_sample_keeps_all_real_no_and_fills_with_decoys():
    cases = [_case(i, "A" if i % 2 else "B", "yes") for i in range(20)]
    cases += [_case(100 + i, "A", "no_real") for i in range(2)]
    cases += [_case(200 + i, "B", "no_decoy") for i in range(20)]
    kinds = [c.kind for c in v.pair_sample(cases, seed=1, size=10, yes=6)]
    assert sorted(kinds) == ["no_decoy"] * 2 + ["no_real"] * 2 + ["yes"] * 6
