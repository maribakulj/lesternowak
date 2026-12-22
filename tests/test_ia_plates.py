"""Voie `ia_djvu_plates` : notices « PLATE N » et planches, sur pages synthétiques."""

from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from lesternowak import ia_plates as pl
from lesternowak.ia_djvu import parse_djvu
from lesternowak.models import ArtworkRef

ROOT = Path(__file__).parents[1]
CFG = pl.load_plate_config(ROOT / "config" / "catalogues" / "hill-1909.yaml")


def _page(*blocks: list[tuple[str, int]]) -> str:
    """`blocks` : listes de (ligne, y en pixels) sur une page de 1000 x 1000."""
    paragraphs = ""
    for block in blocks:
        lines = ""
        for text, y in block:
            words, x = "", 100
            for w in text.split():
                words += f'<WORD coords="{x},{y + 15},{x + 8 * len(w)},{y}">{w}</WORD>'
                x += 8 * len(w) + 5
            lines += f"<LINE>{words}</LINE>"
        paragraphs += f"<PARAGRAPH>{lines}</PARAGRAPH>"
    return f'<OBJECT width="1000" height="1000">{paragraphs}</OBJECT>'


def _pages(*pages: str):
    return parse_djvu(f"<DjVuXML><BODY>{''.join(pages)}</BODY></DjVuXML>".encode())


NOTICE = _page(
    [("PLATES", 40)],
    [("PLATES 27, 28", 250)],
    [("THE CNIDIAN APHRODITE", 290)],
    [("Rome, Vatican Roman copy of an original by a master", 340)],
    [
        ("The goddess is laying aside her drapery, about to go", 420),
        ("down into the bath, a vase standing by her side there.", 440),
    ],
    [("See p. 27.", 600)],
    [("135", 860)],
)


def test_notice_header_title_sections_and_exact_text():
    page = _pages(NOTICE)[0]
    assert pl.is_notice_page(CFG, page)
    n = pl.parse_notice(CFG, page, 0, 1)
    assert n.numbers == ["27", "28"]
    assert n.title == "THE CNIDIAN APHRODITE"
    assert [s for s, _ in n.body] == ["identification", "description", "see_also"]
    for _, blk in n.body:
        assert page.text[blk.start : blk.end] == "\n".join(ln.text for ln in blk.lines)


def test_unreadable_number_gives_a_notice_without_number():
    page = _pages(NOTICE.replace(">27,</WORD>", ">G6</WORD>").replace(">28</WORD>", ">_</WORD>"))[0]
    n = pl.parse_notice(CFG, page, 0, 1)
    assert n.numbers == []


def test_plate_number_is_read_or_nothing():
    lines = [
        ln
        for b in _pages(_page([("PLATE 2", 20)], [("BUST OF A MAIDEN", 800)]))[0].blocks
        for ln in b.lines
    ]
    p = pl.read_plate_page(CFG, lines, 5)
    assert (p.number, p.title_lines) == ("2", ("BUST OF A MAIDEN",))
    lines = [ln for b in _pages(_page([("PLATE 8G", 20)]))[0].blocks for ln in b.lines]
    assert pl.read_plate_page(CFG, lines, 5).number is None


def _match(number, view=5, title=("BUST OF A MAIDEN",), times=1):
    art = ArtworkRef(id="a", catalogue_number="2", title="BUST OF A MAIDEN")
    plate = pl.PlatePage(view, number, "", title)
    return pl.match_plate(CFG, plate, Counter({number: times}), {"2": [(art, 4)]})


def test_match_by_number_with_abstaining_vetoes():
    assert _match("2")[0].id == "a"
    assert _match("2", title=())[0].id == "a"  # légende non lue : le numéro suffit
    for kwargs in ({"view": 9}, {"title": ("THE FIGHTING PERSIAN",)}, {"times": 2}):
        art, why = _match("2", **kwargs)
        assert art is None and why
    assert _match(None)[0] is None
    assert _match("3")[0] is None


def test_restricted_or_unread_plate_has_unknown_image_rights():
    sheet = {
        "book_images": {
            "pd_status": True,
            "pd_basis": "base",
            "restricted_plates": {69: "photographe nommé"},
        }
    }
    at = datetime(2026, 12, 22, tzinfo=UTC)
    decisions = {
        n: {d.decision.value for d in pl.plate_image_rights(sheet, n, at)}
        for n in ("2", "69", None)
    }
    assert decisions == {"2": {"allow"}, "69": {"unknown"}, None: {"unknown"}}
