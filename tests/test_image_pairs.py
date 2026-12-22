"""Lot I1 : découpe des reproductions, rattachement, paires (hors ligne).

Toutes les images sont synthétiques (dessinées ici avec Pillow) ; le djvu.xml est construit à la
volée par la fixture de `test_ia_numbered`. Aucune page réelle, aucun accès réseau.
"""

import json
import random
from datetime import UTC, datetime

from PIL import Image, ImageDraw

from lesternowak import export, image_pairs
from lesternowak import ia_djvu as ia
from lesternowak import ia_numbered as nb
from lesternowak.models import Decision, Evidence, ImagePair, LinkStatus
from lesternowak.page_images import (
    NoticeAnchor,
    Region,
    _union_overlapping,
    attribute,
    detect_regions,
)
from test_ia_numbered import META, ROOT, cfg, djvu_xml

W, H = 700, 1000


def page(*plates, dashes=()):
    """Page claire ; `plates` : boîtes en pixels hachurées ; `dashes` : fausses lignes de texte."""
    rng = random.Random(1)
    im = Image.new("L", (W, H), 235)
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in plates:
        for y in range(y0, y1, 3):
            d.line([(x0, y), (x1, y + rng.randint(-1, 1))], fill=40, width=2)
    for x0, y0, x1, y1 in dashes:
        for x in range(x0, x1, 9):
            d.rectangle([x, y0, x + 6, y1], fill=40)
    return im.convert("RGB")


def box(x0, y0, x1, y1):
    return (x0 / W, y0 / H, x1 / W, y1 / H)


def kept(regions):
    return [r for r in regions if not r.rejected]


def close(a, b):
    return all(abs(x - y) < 0.02 for x, y in zip(a, b, strict=True))


# --- détection -----------------------------------------------------------------------------------


def test_one_image_and_ocr_text_erased():
    text = (100, 700, 600, 714)
    im = page((150, 200, 550, 500), dashes=[text])
    found = kept(detect_regions(im, [("Premier essai de Meryon", box(*text))]))
    assert len(found) == 1 and close(found[0].bbox, box(150, 200, 550, 500))


def test_two_images_side_by_side_and_stacked_on_paper():
    side = kept(detect_regions(page((60, 200, 330, 500), (370, 200, 640, 500)), []))
    assert len(side) == 2 and side[0].bbox[2] < side[1].bbox[0]
    stacked = kept(detect_regions(page((100, 100, 600, 350), (100, 370, 600, 620)), []))
    assert len(stacked) == 2  # séparées par du papier seul : jamais recollées


def test_no_image():
    lines = [(100, y, 600, y + 12) for y in range(100, 800, 40)]
    im = page(dashes=lines)
    ocr = [("Texte ordinaire de la notice", box(*b)) for b in lines]
    assert kept(detect_regions(im, ocr)) == [] and kept(detect_regions(page(), [])) == []


def test_wide_unread_text_line_is_rejected():
    regions = detect_regions(page(dashes=[(80, 400, 620, 425)]), [])
    assert [r.rejected for r in regions] == ["text_like"]


def test_image_split_by_its_own_writing_is_merged():
    line = (200, 402, 500, 414)
    im = page((200, 200, 500, 398), (200, 418, 500, 600), dashes=[line])
    found = kept(detect_regions(im, [("Vers ecrits dans la planche", box(*line))]))
    assert len(found) == 1 and close(found[0].bbox, box(200, 200, 500, 600))


# --- rattachement --------------------------------------------------------------------------------

ANCHORS = [NoticeAnchor("a", 1, 0.1, 3), NoticeAnchor("b", 3, 0.6, 3)]


def test_attribution_header_continuation_and_unresolved():
    assert attribute(1, (0.2, 0.2, 0.8, 0.5), ANCHORS).key == "a"
    assert attribute(3, (0.2, 0.7, 0.8, 0.9), ANCHORS).key == "b"
    cont = attribute(2, (0.2, 0.2, 0.8, 0.5), ANCHORS)
    assert (cont.key, cont.rule) == ("a", "continuation")  # notice commencée page précédente
    amb = attribute(3, (0.2, 0.1, 0.8, 0.4), ANCHORS)  # deux notices, aucun en-tête au-dessus
    assert amb.key is None and amb.candidates == ("a", "b") and amb.rule == "unresolved"
    assert attribute(9, (0.2, 0.2, 0.8, 0.5), ANCHORS).key is None  # hors de toute notice


def test_book_image_rights_unknown_without_inventory_block():
    now = datetime.now(UTC)
    assert {r.decision for r in image_pairs.book_image_rights({}, now)} == {Decision.unknown}
    block = {"book_images": {"pd_status": True, "pd_basis": "1907", "evidence_url": "u"}}
    assert {r.decision for r in image_pairs.book_image_rights(block, now)} == {Decision.allow}


# --- bout en bout --------------------------------------------------------------------------------


def test_build_pairs_end_to_end(tmp_path):
    text = "Texte de commentaire assez long pour devenir un passage de la notice courante."
    pages = [
        [["31. — LE PONT"], [text]],
        [[text + " Suite de la notice."]],
    ]
    body = djvu_xml(pages)

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    c = cfg()
    c.first_page, c.last_page, c.first_number, c.last_number = 1, 2, 31, 31
    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    nb.build_numbered_volume(c, client, out, root=ROOT)
    cache = tmp_path / "cache" / c.identifier / "pages"
    cache.mkdir(parents=True)
    page((150, 300, 550, 600)).save(cache / "f1.jpg")
    page((60, 300, 330, 600), (370, 300, 640, 600)).save(cache / "f2.jpg")

    rep = image_pairs.build_pairs(c, client, out, root=ROOT)
    assert (rep["notices"], rep["notices_with_image"], rep["images"]) == (1, 1, 3)
    pairs = export.read_jsonl(out / "pairs.jsonl", ImagePair)
    assert {p.status for p in pairs} == {LinkStatus.machine_proposed}
    assert all(p.span_ids and (out / p.figure.local_path).exists() for p in pairs)
    assert all([t.span_id for t in p.passages] == p.span_ids for p in pairs)
    assert pairs[0].figure.viewer_url.endswith("/page/n0/mode/1up")
    assert (out / "pairs_contact_sheet.png").exists()
    again = image_pairs.build_pairs(c, client, out, root=ROOT)
    assert [p.id for p in export.read_jsonl(out / "pairs.jsonl", ImagePair)] == [
        p.id for p in pairs
    ]
    assert again["images"] == 3


# --- second volume (Degas) : boîtes recouvrantes, notices côte à côte, sans référentiel -----------


def test_nested_detail_and_double_box_are_one_image():
    outer = Region((0.2, 0.1, 0.8, 0.6), 0.9)
    detail = Region((0.2, 0.1, 0.3, 0.16), 0.5)
    shifted = Region((0.2, 0.12, 0.8, 0.65), 0.8)
    apart = Region((0.2, 0.7, 0.8, 0.9), 0.9)
    noise = Region((0.3, 0.2, 0.31, 0.21), 0.5, "too_small")
    got = _union_overlapping([outer, detail, shifted, apart, noise])
    assert [r.bbox for r in got] == [(0.2, 0.1, 0.8, 0.65), apart.bbox, noise.bbox]


def test_side_by_side_headers_are_told_apart_by_column():
    row = [
        NoticeAnchor("g", 1, 0.100, 1, 0.10, 0.45),
        NoticeAnchor("d", 1, 0.101, 1, 0.55, 0.90),
    ]
    assert attribute(1, (0.1, 0.2, 0.4, 0.5), row).key == "g"
    assert attribute(1, (0.6, 0.2, 0.9, 0.5), row).key == "d"
    wide = attribute(1, (0.1, 0.2, 0.9, 0.5), row)  # couvre les deux colonnes
    assert wide.key is None and wide.candidates == ("g", "d") and wide.rule == "unresolved"


def test_continuation_from_last_notice_unresolved_when_volume_announces_more(tmp_path):
    text = "Texte de commentaire assez long pour devenir un passage de la notice courante."
    body = djvu_xml([[["31. — LE PONT"], [text]], [[text + " Suite."]]])

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    c = cfg()
    c.first_page, c.last_page, c.first_number, c.last_number = 1, 2, 31, 33
    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    nb.build_numbered_volume(c, client, out, root=ROOT)
    cache = tmp_path / "cache" / c.identifier / "pages"
    cache.mkdir(parents=True)
    for name in ("f1.jpg", "f2.jpg"):
        page((150, 300, 550, 600)).save(cache / name)

    image_pairs.build_pairs(c, client, out, root=ROOT)
    head, cont = export.read_jsonl(out / "pairs.jsonl", ImagePair)
    assert head.status == LinkStatus.machine_proposed  # en-tête au-dessus : inchangé
    assert (cont.status, cont.artwork_id, cont.span_ids) == (LinkStatus.unresolved, None, [])
    assert cont.candidate_artwork_ids == [head.artwork_id]
    assert "jusqu'à 33" in cont.evidence.explanation

    c.last_number = 31  # la dernière notice trouvée est bien la dernière annoncée
    image_pairs.build_pairs(c, client, out, root=ROOT)
    pairs = export.read_jsonl(out / "pairs.jsonl", ImagePair)
    assert {p.status for p in pairs} == {LinkStatus.machine_proposed}


def test_blank_crops_and_library_stamps_are_rejected():
    page = Image.new("L", (700, 1000), 230)
    draw = ImageDraw.Draw(page)
    draw.rectangle([100, 100, 600, 450], fill=203)  # fond de page un peu plus sombre
    draw.rectangle([200, 600, 420, 740], outline=80, width=5)
    draw.rectangle([230, 640, 390, 700], fill=120)
    text = ("PUBLIC LIBRARY", (0.32, 0.62, 0.55, 0.64))
    assert [r.rejected for r in detect_regions(page, [text])] == ["blank", "library_stamp"]
    assert [r.rejected for r in detect_regions(page, [])] == ["blank", None]


def test_long_strip_on_page_edge_is_rejected_but_not_inside_the_page():
    strip = detect_regions(page((640, 30, 679, 970)), [])
    assert [r.rejected for r in strip] == ["edge_strip"]
    assert [r.rejected for r in detect_regions(page((300, 100, 345, 800)), [])] == [None]


def test_abnormal_image_count_makes_pairs_unresolved():
    def pair(i, key):
        return ImagePair.model_construct(
            id=str(i),
            artwork_id=key,
            status=LinkStatus.machine_proposed,
            evidence=Evidence(
                mechanism="page_layout:continuation", quoted_heading="", explanation="x"
            ),
        )

    pairs = [pair(i, "heavy") for i in range(7)]
    pairs += [pair(10, "a"), pair(11, "b"), pair(12, "c")]
    image_pairs.mark_abnormal(cfg(), pairs, {})
    assert [p.status == LinkStatus.unresolved for p in pairs] == [True] * 7 + [False] * 3
    assert "médiane" in pairs[0].evidence.explanation


def _page_with(draw_region):

    im = Image.new("L", (700, 1000), 235)
    draw_region(ImageDraw.Draw(im))
    return im.convert("RGB")


def _rows(draw, ys, height=10):
    """Lignes d'écriture : bâtons serrés, séparés par du papier."""
    for n, y in enumerate(ys):
        for x in range(140 + 6 * (n % 2), 560, 12):
            draw.rectangle([x, y, x + 1, y + height], fill=20)


def test_text_lines_on_bare_paper_are_rejected():
    page = _page_with(lambda d: _rows(d, range(300, 420, 20)))
    assert [r.rejected for r in detect_regions(page, [])] == ["text_lines"]


def test_two_lines_of_writing_are_only_doubtful():
    page = _page_with(lambda d: _rows(d, (300, 350), height=40))
    (region,) = [r for r in detect_regions(page, []) if not r.rejected]
    assert "écriture seule possible" in region.doubt


def test_lettering_read_by_ocr_is_rejected_but_needs_a_word():
    def letters(draw):
        for x in range(150, 530, 30):
            draw.rectangle([x, 300, x + 24, 380], outline=20, width=6)

    page = _page_with(letters)
    box = (150 / 700, 0.3, 540 / 700, 0.38)
    assert [r.rejected for r in detect_regions(page, [("Crapaud", box)])] == ["lettering"]
    assert [r.rejected for r in detect_regions(page, [("~ . ^", box)])] == [None]


def test_tonal_plate_with_engraved_text_stays_an_image():
    def plate(draw):
        draw.rectangle([140, 300, 560, 700], fill=170)
        _rows(draw, range(320, 680, 24))

    box = (0.2, 0.3, 0.8, 0.7)
    (region,) = detect_regions(_page_with(plate), [("Une longue légende gravée", box)])
    assert region.rejected is None and region.doubt == ""


def test_line_drawing_is_neither_rejected_nor_doubtful():
    def drawing(draw):
        for dx in (0, 90, 180, 270):
            draw.line([(150 + dx, 300), (250 + dx, 450), (160 + dx, 650)], fill=20, width=8)
        draw.line([(150, 420), (520, 480)], fill=20, width=8)

    (region,) = detect_regions(_page_with(drawing), [])
    assert region.rejected is None and region.doubt == ""
