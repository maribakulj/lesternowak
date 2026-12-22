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


def _segment(*pages: str):
    parsed = _pages(*pages)
    cfg = ch.ChapterConfig(**{**vars(CFG), "first_page": 1, "last_page": len(parsed)})
    return ch.segment_chapters(parsed, cfg)


def _chapter(numeral: str, title: str, y: int = 220) -> str:
    return _page([(numeral, 450, 170)], [(title, 200, y)], _prose(260))


def test_misread_roman_numerals_do_not_hide_the_title():
    for numeral in ("n", "vm", "TV.", "s*"):
        chapters, _, _ = _segment(OPENING, _chapter(numeral, "THE RAT KILLER"))
        assert [c.title for c in chapters][1:] == ["THE RAT KILLER"], numeral
        assert all(ln.text != numeral for _, _, b in chapters[1].body for ln in b.lines)
    assert ch.normalize_title("TV. THE SOWER") == "SOWER"
    assert ch.normalize_title("ST. CECILIA") == "ST CECILIA"
    assert _segment(_chapter("vn", "WAR"))[0][0].title == "WAR"


def test_text_of_another_work_is_cut_off():
    plate = _page([("THE RAT KILLER", 300, 830)])
    missed = _page(_prose(100), [("THE RAT KILLER", 200, 500)], _prose(540))
    chapters, _, _ = _segment(OPENING, missed, plate)
    assert [(c.title, c.cut_start) for c in chapters][1:] == [("THE RAT KILLER", True)]
    assert [pi for pi, _, _ in chapters[0].body] == [0, 1]
    assert chapters[0].body[1][2].lines[-1].bbox[1] < 0.5


def test_title_read_in_lowercase_and_prose_mentions():
    plate = _page([("ANGELS' HEADS", 300, 830)])
    heading = _page([("angels' heads", 300, 240)], _prose(280))
    assert [c.cut_start for c in _segment(OPENING, heading, plate)[0]] == [False, True]
    doubtful = _page(_prose(100), [("angels' heads", 300, 500)])
    assert _segment(OPENING, doubtful, plate)[0][0].doubt
    mention = _page([*_prose(100), ("angels' heads", 100, 200)])
    assert not _segment(OPENING, mention, plate)[0][0].doubt
