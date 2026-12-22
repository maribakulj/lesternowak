"""Voie `ia_djvu_lots` : notices de lot et planches numérotées, sur pages synthétiques."""

import io
import json
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

from lesternowak import export
from lesternowak import ia_djvu as ia
from lesternowak import ia_lots as lots
from lesternowak.alto import Line, Word
from lesternowak.models import ArtworkRef, ImagePair, LinkStatus, Span
from test_ia_numbered import ROOT

CFG = ROOT / "config/catalogues/doucet-1912-p1.yaml"
W, H = 1000, 1500
META = {"metadata": {"title": "Catalogue inventé"}}


def djvu_xml(pages: list[list[tuple[str, int, int]]]) -> bytes:
    """Une ligne par bloc : (texte, x du centre en millièmes, y en pixels)."""
    out = ['<?xml version="1.0" encoding="UTF-8"?><DjVuXML><BODY>']
    for page in pages:
        out.append(f'<OBJECT width="{W}" height="{H}"><HIDDENTEXT><PAGECOLUMN><REGION>')
        for text, center, y in page:
            words = text.split()
            x = center - sum(8 * len(w) + 10 for w in words) // 2
            out.append("<PARAGRAPH><LINE>")
            for word in words:
                out.append(
                    f'<WORD coords="{x},{y + 25},{x + 8 * len(word)},{y}">{escape(word)}</WORD>'
                )
                x += 8 * len(word) + 10
            out.append("</LINE></PARAGRAPH>")
        out.append("</REGION></PAGECOLUMN></HIDDENTEXT></OBJECT>")
    out.append("</BODY></DjVuXML>")
    return "".join(out).encode()


DESCRIPTION = "Une figure inventée, vue de profil, assise près d'une fenêtre ouverte."


def notice(number: str | None, title: str, y: int = 300, artist: bool = True):
    page = []
    if artist:
        page += [("DURAND", 500, y), ("(PIERRE)", 500, y + 40)]
    if number:
        page.append((number, 500, y + 80))
    page += [
        (title, 500, y + 120),
        (DESCRIPTION, 500, y + 180),
        ("Sanguine.", 300, y + 240),
        ("Haut., 100 millim.; larg., 80 millim.", 600, y + 280),
        ("Collection de M. Untel.", 400, y + 340),
        ("Cadre ancien, bois doré.", 400, y + 400),
    ]
    return page


def plate(caption: str | None) -> list[tuple[str, int, int]]:
    return [(caption, 500, 1180)] if caption else []


def plate_jpeg(box: bool) -> bytes:
    im = Image.new("RGB", (700, 1050), (240, 230, 200))
    if box:
        ImageDraw.Draw(im).rectangle([150, 200, 550, 800], fill=(60, 50, 40))
    out = io.BytesIO()
    im.save(out, "JPEG")
    return out.getvalue()


PAGES = [
    notice("1", "La Fileuse."),
    plate("1"),
    notice(None, "Le Berger."),  # numéro illisible entre 1 et 3 : déduit
    plate(None),
    notice("3", "La Source.") + notice("3 bis", "Le Puits.", y=900, artist=False),
    plate("3 bis"),
    plate("9"),
]


def build(tmp_path):
    cfg = lots.load_lot_config(CFG)
    cfg.first_page, cfg.last_page, cfg.last_number = 1, len(PAGES), 0
    body = djvu_xml(PAGES)

    def opener(url, headers):
        if url.endswith("_djvu.xml"):
            return 200, {}, body
        if url.endswith(".jpg"):
            return 200, {}, plate_jpeg(True)
        return 200, {}, json.dumps(META).encode()

    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    return cfg, client, out


def test_notices_numbers_and_plate_pairs(tmp_path):
    cfg, client, out = build(tmp_path)
    rep = lots.build_lot_volume(cfg, client, out, root=ROOT)
    assert rep["numbers"] == {"read": 3, "sequence": 1}
    arts = export.read_jsonl(out / "artworks.jsonl", ArtworkRef)
    assert [a.catalogue_number for a in arts] == ["1", "2", "3", "3 bis"]
    assert arts[1].flags == ["number_from_sequence"] and arts[3].title == "Le Puits."

    rep = lots.build_lot_pairs(cfg, client, out, root=ROOT)
    pairs = export.read_jsonl(out / "pairs.jsonl", ImagePair)
    assert [(p.figure.caption, p.status) for p in pairs] == [
        ("1", LinkStatus.machine_proposed),
        ("", LinkStatus.unresolved),
        ("3 bis", LinkStatus.machine_proposed),
        ("9", LinkStatus.unresolved),
    ]
    first = pairs[0]
    assert first.artwork_id == arts[0].id and pairs[2].artwork_id == arts[3].id
    assert first.evidence.mechanism == "plate_caption_number"
    assert first.evidence.quoted_heading == "1"
    assert pairs[1].artwork_id is None and pairs[1].span_ids == []
    assert pairs[1].candidate_artwork_ids == [arts[1].id]
    spans = {s.id: s for s in export.read_jsonl(out / "spans.jsonl", Span)}
    assert {t.category: spans[t.span_id].text for t in first.passages}["describes"] == DESCRIPTION
    assert "provenance_sale" in {t.category for t in first.passages}
    assert rep["pairs_proposed"] == 2 and (out / "pairs_contact_sheet.png").exists()
    assert {r.decision for r in first.rights} == {"allow"}


def line(text: str, y: float, x: float = 0.5) -> Line:
    return Line(text=text, bbox=(x - 0.02, y, x + 0.02, y + 0.01), words=[], src_bbox=(0, 0, 0, 0))


def test_caption_number_must_be_alone_and_well_formed():
    box = (0.2, 0.2, 0.8, 0.75)
    assert lots.read_caption(box, [line("39 bis", 0.8)]).label == "39 bis"
    assert lots.read_caption(box, [line("SI", 0.8)]) == lots.Caption("SI", None)
    assert lots.read_caption(box, [line("1 Obis", 0.8)]).label is None
    assert lots.read_caption(box, [line("12", 0.8), line("13", 0.82)]).label is None
    assert lots.read_caption(box, [line("12", 0.95)]) == lots.Caption("", None)
    # deux images sur une planche : la légende du bas n'est pas lue par l'image du haut
    assert lots.read_caption((0.2, 0.1, 0.8, 0.4), [line("40", 0.46)], next_top=0.43).label is None


def test_duplicate_caption_number_is_unresolved():
    art = ArtworkRef(id="a", catalogue_number="5")
    p = lots.Plate(1, (0, 0, 1, 1), 1.0, lots.Caption("5", "5"))
    assert [(a, bool(why)) for a, why in lots.match_plates([p, p], [art])] == [(None, True)] * 2


def test_sequence_inference_needs_an_exact_count():
    a, b, c = (lots.Lot(i, 0) for i in range(3))
    a.read_as, c.read_as = 1, 4  # un seul illisible pour deux numéros manquants
    lots.number_lots([a, b, c], 6)
    assert (a.number, b.number, c.number) == (1, None, 4)


def test_side_caption_only_when_nothing_below():
    box = (0.15, 0.15, 0.8, 0.8)
    side = line("147", 0.47, x=0.85)
    assert lots.read_caption(box, [side]).label is None
    assert lots.read_caption(box, [side], side=True).label == "147"
    assert lots.read_caption(box, [side, line("9", 0.82)], side=True).label == "9"


def test_numbering_may_start_after_a_previous_part():
    a, b, c = (lots.Lot(i, 0) for i in range(3))
    b.read_as = 93
    lots.number_lots([a, b, c], 6, 94, first_number=92)
    assert [x.number for x in (a, b, c)] == [92, 93, 94]


def test_noisy_number_needs_a_single_numeric_word_in_bounds():
    cfg = lots.load_lot_config(CFG.with_name("doucet-1912-p2.yaml"))

    def noisy(*words):
        ws = [Word(t, (x - 0.02, 0.3, x + 0.02, 0.31)) for t, x in words]
        ln = line(" ".join(w.text for w in ws), 0.3)
        ln.words = ws
        m = lots._noisy_number(cfg, ln)
        return m and m["num"]

    assert noisy(("100", 0.5), ("p00%°", 0.7)) == "100"
    assert noisy(("|", 0.3), ("115", 0.5)) == "115"
    assert noisy(("162", 0.5), ("170", 0.55)) is None  # deux nombres
    assert noisy(("n°", 0.4), ("114.", 0.5)) is None  # renvoi
    assert noisy(("24", 0.5)) is None  # hors du volume


def test_dimensions_at_the_margin_and_plinth(tmp_path):
    """Des mesures alignées à droite ne sont pas une annotation ; celles d'un socle ne font pas
    une notice suspecte."""
    cfg = lots.load_lot_config(CFG.with_name("doucet-1912-p2.yaml"))
    cfg.first_page, cfg.last_page, cfg.last_number, cfg.first_number = 1, 1, 0, 1
    page = [
        ("COLLECTION JACQUES DOUCET", 500, 60),
        ("DURAND", 500, 250),
        ("(PIERRE)", 500, 290),
        ("1", 500, 340),
        ("Buste inventé.", 500, 380),
        (DESCRIPTION, 500, 440),
        ("Haut., 47 cent.", 800, 500),
        ("Socle en marbre inventé.", 400, 560),
        ("Haut., 8 cent.", 500, 620),
    ]
    (lot,) = lots.segment_lots(ia.parse_djvu(djvu_xml([page])), cfg)
    assert (lot.number, lot.dimensions, lot.suspect) == (1, 1, False)
