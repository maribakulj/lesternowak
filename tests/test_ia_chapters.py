"""Voie `ia_djvu_chapters` : chapitres titrés et planches titrées, sur pages synthétiques."""

from pathlib import Path

from PIL import Image

from lesternowak import ia_chapters as ch
from lesternowak.ia_djvu import parse_djvu

ROOT = Path(__file__).parents[1]
CFG = ch.load_chapter_config(ROOT / "config" / "catalogues" / "hurll-rembrandt-1899.yaml")


def _page(*blocks: list[tuple[str, int, int]]) -> str:
    """`blocks` : listes de (ligne, x, y en pixels) sur une page de 1000 x 1000."""
    paragraphs = ""
    for block in blocks:
        lines = ""
        for text, x, y in block:
            words = ""
            for w in text.split():
                words += f'<WORD coords="{x},{y + 15},{x + 8 * len(w)},{y}">{w}</WORD>'
                x += 8 * len(w) + 5
            lines += f"<LINE>{words}</LINE>"
        paragraphs += f"<PARAGRAPH>{lines}</PARAGRAPH>"
    return f'<OBJECT width="1000" height="1000">{paragraphs}</OBJECT>'


def _pages(*pages: str):
    return parse_djvu(f"<DjVuXML><BODY>{''.join(pages)}</BODY></DjVuXML>".encode())


def _prose(y: int, n: int = 4) -> list[tuple[str, int, int]]:
    return [("the story of the patriarch reads like a romance indeed", 100, y + 25 * i)
            for i in range(n)]  # fmt: skip


OPENING = _page(
    [("VI", 450, 170)],
    [("THE GOOD SAMARITAN, OR THE TRAVELLER", 200, 220)],
    _prose(260),
)
PLATE = _page(
    [("Photographed from original etching by a house", 100, 800)],
    [("THE GOOD SAMARITAN", 300, 830)],
    [("Museum of Fine Arts, Boston", 300, 860)],
)
NEXT = _page(
    [("34 REMBRANDT", 100, 40)],
    _prose(100),
    [("^ St. Luke, chapter x. verses 30-37.", 200, 880)],
)


def test_chapters_plates_paragraphs_and_exact_text():
    pages = _pages(OPENING, PLATE, NEXT)
    cfg = ch.ChapterConfig(**{**vars(CFG), "first_page": 1, "last_page": 3})
    chapters, plates, orphans = ch.segment_chapters(pages, cfg)
    assert (len(chapters), plates, orphans) == (1, [2], [])
    assert chapters[0].title == "THE GOOD SAMARITAN, OR THE TRAVELLER"
    assert [(pi, s) for pi, s, _ in chapters[0].body] == [(0, "body"), (2, "body"), (2, "footnote")]
    for pi, _, blk in chapters[0].body:
        assert pages[pi].text[blk.start : blk.end] == "\n".join(ln.text for ln in blk.lines)


def test_title_normalisation():
    assert ch.normalize_title("I CHRIST PREACHING") == "CHRIST PREACHING"
    assert ch.normalize_title("' PORTRAIT OF JAN SIX") == "PORTRAIT OF JAN SIX"
    assert ch.normalize_title("XII. THE CHURCH AT GRÉVILLE") == "CHURCH AT GREVILLE"
    assert ch.title_keys("THE SORTIE OF THE CIVIC GUARD, OR THE NIGHT WATCH") >= {
        "SORTIE OF THE CIVIC GUARD",
        "NIGHT WATCH",
    }


def test_match_is_strict_and_abstains():
    by_title = {"PORTRAIT OF SASKIA": ["a"], "THREE TREES": ["b", "c"]}

    def match(*texts):
        lines = [ln for t in texts for b in _pages(_page([(t, 100, 800)]))[0].blocks
                 for ln in b.lines]  # fmt: skip
        return ch.match_title(ch.caption_lines(lines), by_title)[0]

    assert match("PORTRAIT OF SASKIA") == "a"
    assert match("PORTRAIT OI' SASKJA") is None  # OCR différent : abstention
    assert match("THE THREE TREES") is None  # deux chapitres
    assert match("^I^VJ^^^^^^H") is None


def test_quarter_turn_follows_reading_direction():
    def caption(first_y: int, last_y: int):
        xml = (
            f'<OBJECT width="1000" height="1000"><PARAGRAPH><LINE>'
            f'<WORD coords="900,{first_y},915,{first_y - 80}">THE</WORD>'
            f'<WORD coords="900,{last_y},915,{last_y - 80}">SOWER</WORD>'
            f"</LINE></PARAGRAPH></OBJECT>"
        )
        return [ln for b in _pages(xml)[0].blocks for ln in b.lines]

    assert ch.quarter_turn(caption(700, 600), 1000, 1000) == Image.Transpose.ROTATE_270
    assert ch.quarter_turn(caption(400, 500), 1000, 1000) == Image.Transpose.ROTATE_90
