"""Voie ia_djvu, hors ligne : fixture djvu.xml d'une page réduite (domaine public)."""

import json
from pathlib import Path

import pytest

from lesternowak import export, review
from lesternowak import ia_djvu as ia
from lesternowak.alto import AltoPage, Block, Line
from lesternowak.models import ArtworkRef, Link, LinkStatus, Span
from lesternowak.referentials import ReferenceArtwork

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config/catalogues/met-catalogue-paintings-1926-8ed.yaml"
FIXTURE = (ROOT / "tests/fixtures/ia/mini_djvu.xml").read_bytes()
META = {"metadata": {"title": "Catalogue of paintings", "date": "1926", "collection": ["getty"]}}


def cfg() -> ia.IaConfig:
    c = ia.load_ia_config(CFG_PATH)
    c.first_page, c.last_page = 1, 1
    return c


def ref(n: str, dims: tuple[float, float], credit="Purchase, 1871", year=1871) -> ReferenceArtwork:
    return ReferenceArtwork(
        ref_id=f"met:{n}",
        source="met",
        external_id=n,
        accession_number=f"71.{n}",
        title=f"Titre {n}",
        artist="Jan Bruegel the Elder",
        dimensions_cm=dims,
        credit_line=credit,
        accession_year=year,
        collection_url=f"https://example.org/{n}",
        department="European Paintings",
        image_url=f"https://example.org/{n}.jpg",
        image_license="cc0",
        is_public_domain=True,
    )


# --- dimensions en pouces ----------------------------------------------------------------------


def test_inch_tokens_ocr_degrades():
    assert ia.inch_token("383") == ([38], None)  # « 38 3/8 » écrasé : entier + chiffre de fraction
    assert ia.inch_token("10%") == ([10, 1], None)
    assert ia.inch_token("7z") == ([7], None)
    assert ia.inch_token("g4oh") == ([], None)  # jeton sans chiffre initial : rien d'inventé
    assert 52 in ia.inch_token("52745")[0]
    assert ia.inch_token("28 3/4") == ([28], 28.75)


def test_parse_dims_line_inches_to_cm_only_when_exact():
    d = ia.parse_dims_line("H. 28 3/4 in. W. 36 1/2 in. Canvas.")
    assert d["h_cm"] == pytest.approx(73.0, abs=0.1) and d["w_cm"] == pytest.approx(92.7, abs=0.1)
    d = ia.parse_dims_line("H. 1587 in. W.2253 in. Canvas. Signed: X.")
    assert d["h_cm"] is None and 15 in d["h_in_options"] and 22 in d["w_in_options"]
    d = ia.parse_dims_line("H.313in. W.4531n. Canvas.")  # « in » lu « 1n »
    assert 31 in d["h_in_options"] and 45 in d["w_in_options"]
    assert ia.parse_dims_line("Signed: Corot. Canvas.") is None
    assert ia.parse_dims_line("H. gin. W. 18in. Wood.") is None


# --- lecture et segmentation -------------------------------------------------------------------


def test_parse_djvu_normalized_coordinates():
    (page,) = ia.parse_djvu(FIXTURE)
    assert (page.width, page.height) == (2547, 3978)
    words = [w for b in page.blocks for ln in b.lines for w in ln.words]
    assert words and all(0 <= v <= 1 for w in words for v in w.bbox)
    assert all(w.bbox[0] < w.bbox[2] and w.bbox[1] < w.bbox[3] for w in words)  # y haut < y bas
    assert page.text.splitlines()[0] == "BRUEGEL— BRUSH"


def test_segmentation_notices_artist_and_attributes():
    c = cfg()
    pages = ia.parse_djvu(FIXTURE)
    ns = ia.segment_ia(pages, c.segmentation, 1, 1)
    assert len(ns) == 2
    assert ns[0].artist and ns[0].artist.name == "BRUEGEL, JAN, THE ELDER"
    assert ns[0].lines[0][2].text.startswith("THE HILL.")
    assert ns[0].credit and ns[0].credit[0][2].text == "Purchase, 1871."
    attrs = ia.extract_attrs(ns[1], {0: "pg"}, c.segmentation)
    kinds = {a["kind"]: a for a in attrs}
    assert kinds["title"]["text"] == "THE WINDMILL"
    assert kinds["credit"]["value"] == {"credit_line": "Purchase, 1871.", "year": 1871}
    assert kinds["dimensions"]["value"]["h_in_options"] == [73, 7]
    for a in attrs:  # offsets exacts sur le texte de la page
        assert pages[0].text[a["char_start"] : a["char_end"]] == a["text"]
    # notice 1 : repérage (« B83-1 / Gallery / 28 ») et titre courant exclus de la notice
    assert not any("Gallery" in ln.text for _, _, ln in ns[0].lines)


def test_artist_value():
    h = ia.Heading("ZORN, ANnperRs. Swedish; born 1860", "ZORN, ANnperRs", 0, 0, 14)
    assert ia.artist_value(h) == "ANnperRs ZORN"


# --- résolution : candidat unique / ambigu -----------------------------------------------------
# « THE HILL » : entiers lus H 7, W 10 ou 1 ; « THE WINDMILL » : H 73 ou 7, W 102 ou 10.

SMALL_A = (19.7, 26.7)  # 7 3/4 x 10 1/2 in. : compatible avec les deux notices
SMALL_B = (19.1, 26.0)  # 7 1/2 x 10 1/4 in. : idem
BIG = (186.0, 260.0)  # 73 x 102 in. : compatible avec la seule notice « THE WINDMILL »


def _build(tmp_path, refs):
    def opener(url, headers):
        body = FIXTURE if url.endswith("_djvu.xml") else json.dumps(META).encode()
        return 200, {}, body

    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    return ia.build_ia_volume(cfg(), client, out, root=ROOT, refs=refs), out


def test_resolution_ambiguous(tmp_path):
    rep, _ = _build(tmp_path, [ref("1", SMALL_A), ref("2", SMALL_B)])
    assert rep["notices"] == 2 and rep["resolved"] == 0
    assert rep["unresolved_by_reason"] == {"candidats multiples": 2}
    assert rep["ambiguous_notices_ge2_candidates"] == 2


def test_resolution_collision_one_object_two_notices(tmp_path):
    rep, out = _build(tmp_path, [ref("1", SMALL_A)])  # candidat unique pour chacune des deux
    assert rep["resolved"] == 0 and rep["met_objects_claimed_by_several_notices"] == 1
    assert rep["unresolved_by_reason"] == {"fiche revendiquée par plusieurs notices": 2}
    arts = export.read_jsonl(out / "artworks.jsonl", ArtworkRef)
    assert all(not a.external_ids for a in arts)


def test_resolution_unique_e2_slice_and_review(tmp_path):
    rep, out = _build(tmp_path, [ref("1", BIG)])
    assert rep["resolved"] == rep["resolved_E2"] == 1 and rep["resolved_with_cc0_image"] == 1
    assert rep["unresolved_by_reason"] == {"moins de 2 attributs concordants": 1}
    spans = {s.id: s for s in export.read_jsonl(out / "spans.jsonl", Span)}
    links = export.read_jsonl(out / "links.jsonl", Link)
    arts = {a.id: a for a in export.read_jsonl(out / "artworks.jsonl", ArtworkRef)}
    assert rep["spans"] == len(spans) == len(links) == 2
    assert all(lk.status == LinkStatus.machine_proposed for lk in links)  # jamais validated
    assert all(sp.text_fidelity == "ocr_raw" for sp in spans.values())
    resolved = [a for a in arts.values() if a.resolution.status == "resolved"]
    assert len(resolved) == 1 and resolved[0].external_ids == [{"scheme": "met", "ref_id": "met:1"}]
    assert resolved[0].artwork_local_id.endswith("#2")
    # droits : texte selon la fiche, mention IA absente consignée ; image CC0 si résolue
    lk = next(k for k in links if k.artwork_id == resolved[0].id)
    assert any("aucune mention de licence" in r.basis for r in lk.rights if r.asset == "text")
    assert any(r.asset == "images" and r.decision.value == "allow" for r in lk.rights)
    other = next(k for k in links if k.artwork_id != resolved[0].id)
    assert not any(r.asset == "images" for r in other.rights)
    # adaptateur de revue : 2 éléments passage-œuvre + 1 élément identity distinct
    items = review.ia_notices_items(out)
    assert sorted(i.kind for i in items) == ["identity", "passage_link", "passage_link"]
    review.check_texts(items, spans)
    ident = next(i for i in items if i.kind == "identity")
    assert ident.artwork.image_display_allowed and ident.artwork.image_url.endswith("1.jpg")
    assert ident.proposal and ident.proposal.evidence_mechanism == "identity_E2_composite"
    assert {h.label.split(" ")[0] for h in ident.highlights} >= {"dimensions", "credit"}
    shown = next(i for i in items if i.kind == "passage_link" and i.artwork.id == resolved[0].id)
    assert shown.artwork.image_display_allowed and shown.artwork.accession_number == "71.1"
    plain = next(i for i in items if i.kind == "passage_link" and i.artwork.id != resolved[0].id)
    assert plain.artwork.image_url is None and not plain.artwork.image_display_allowed


# --- client ------------------------------------------------------------------------------------


def test_client_cache_rate_and_stop(tmp_path):
    calls, t = [], [0.0]
    sleeps = []

    def opener(url, headers):
        calls.append((url, headers["User-Agent"]))
        return 200, {}, b"<x/>"

    def sleep(s):
        sleeps.append(s)
        t[0] += s

    c = ia.IAClient(tmp_path, opener=opener, clock=lambda: t[0], sleep=sleep)
    a = c.djvu("ident")
    c.metadata("ident")
    assert sleeps and sleeps[0] == pytest.approx(1.0)  # au plus 1 requête par seconde
    assert a.sha256 and not a.from_cache
    assert c.djvu("ident").from_cache and len(calls) == 2  # cache
    assert calls[0][1] == ia.USER_AGENT

    def refuse(url, headers):
        return 403, {}, b""

    c2 = ia.IAClient(tmp_path / "b", opener=refuse, sleep=lambda s: None)
    with pytest.raises(ia.IAStop):
        c2.djvu("ident")
    with pytest.raises(ia.IAStop):  # arrêt consigné : aucune nouvelle requête
        c2.metadata("ident")


def test_referential_departments_filter_candidates(tmp_path):
    other = ref("1", (71.1, 91.4)).model_copy(update={"department": "Egyptian Art"})
    rep, _ = _build(tmp_path, [other])
    assert rep["resolved"] == 0


def test_met_image_rights_three_cases():
    from datetime import UTC, datetime

    at = datetime(2026, 12, 15, tzinfo=UTC)
    api = {"image_license": "cc0", "image_url": "https://images.metmuseum.org/a.jpg"}
    d = ia.met_image_rights(api, at)
    assert {x.action for x in d if x.decision.value == "allow"} == {
        "display_pilot",
        *ia.IMAGE_REUSE_ACTIONS,
    }
    assert "Met Open Access" in d[0].basis
    cc0 = {
        "image_license": "cc0",
        "image_url": "https://commons.wikimedia.org/wiki/Special:FilePath/A_one.jpg?width=800",
    }
    d = ia.met_image_rights(cc0, at)
    assert len(d) == 6 and all(x.decision.value == "allow" for x in d)
    assert "Wikimedia Commons (Wikidata P18), licence CC0" in d[0].basis
    assert d[0].evidence_url == "https://commons.wikimedia.org/wiki/File:A_one.jpg"
    pdm = {**cc0, "image_license": "public_domain"}
    d = ia.met_image_rights(pdm, at)
    allow = {x.action for x in d if x.decision.value == "allow"}
    unk = {x.action for x in d if x.decision.value == "unknown"}
    assert allow == {"display_pilot"} and unk == set(ia.IMAGE_REUSE_ACTIONS)
    assert "domaine public" in d[0].basis
    other = ia.met_image_rights({"image_license": "restricted", "image_url": "x"}, at)
    assert [x.decision.value for x in other] == ["unknown"]


# --- mise en page du Met (pages synthétiques) ---------------------------------------------------

M, C, W = 0.10, 0.21, 0.004  # marge, colonne, largeur d'un caractère (coordonnées 0-1)
PROSE = "A wide landscape with a river in the foreground and trees."
DIMS = "H. 10 in. W. 20 in. Canvas."


def page(*blocks) -> AltoPage:
    """Bloc = liste de (x, y, texte) ; page carrée de 1000 px."""
    bs = []
    for i, rows in enumerate(blocks):
        lines = []
        for x, y, t in rows:
            bb = (x, y, min(x + W * len(t), 0.99), y + 0.012)
            lines.append(Line(t, bb, (x * 1000, y * 1000, (bb[2] - x) * 1000, 12.0)))
        bs.append(Block(f"P{i}", (0, 0, 1, 1), lines))
    return AltoPage(1000, 1000, "djvu_pixel", bs, [], ia._layout(bs))


def col(y, *texts):
    return [(C, y + 0.02 * i, t) for i, t in enumerate(texts)]


def notice(y, title, credit="Gift of John Doe, 1900."):
    return [col(y, f"{title}. {PROSE}"), col(y + 0.02, DIMS), col(y + 0.04, credit)]


def seg(*pages):
    return ia.segment_volume(list(pages), cfg().segmentation, 1, len(pages))


def attrs(n, *pages):
    out = ia.extract_attrs(n, dict(enumerate("abcdefgh")), cfg().segmentation)
    for a in out:
        text = pages["abcdefgh".index(a["asset_id"])].text
        assert text[a["char_start"] : a["char_end"]] == a["text"]
    return {a["kind"]: a for a in out}


@pytest.mark.parametrize(
    "header, value",
    [
        ("GIOTTO DI BONDONE. Italian (Florentine); born 1266.", "GIOTTO DI BONDONE"),
        ("RAPHAEL; real name Raffaello Sanzio. Italian; born 1483.", "RAPHAEL"),
        ("MASTER OF THE HOLY KINSHIP. German; unknown.", "MASTER OF THE HOLY KINSHIP"),
        ("SPANISH SCHOOL.", "SPANISH SCHOOL"),
        ("REMBRANDT HARMENSZ. VAN RYN. Dutch; born 1606", "REMBRANDT HARMENSZ. VAN RYN"),
        ("\u2018BIDA, ALEXANDER. French; born 1813.", "ALEXANDER BIDA"),
        ("-BLARENBERGHE, Henri. French; born 1741.", "Henri BLARENBERGHE"),
        ("~ POELENBURGH, Cornelis. Dutch; born 1586.", "Cornelis POELENBURGH"),
        ("DE WIT, Jacos. Dutch; born 1695.", "Jacos DE WIT"),
        ("LE NAIN, THE BroTHers. French; born at Laon.", "THE BroTHers LE NAIN"),
        ("McENTEE, Jervis. American; born 1828.", "Jervis McENTEE"),
    ],
)
def test_artist_header_forms(header, value):
    p = page([(M, 0.2, header)], col(0.25, "Studied in Rome and elsewhere."), *notice(0.3, "A MAN"))
    (n,) = seg(p).notices
    assert ia.artist_value(n.artist) == value


def test_header_inside_block_after_renvoi_and_renvoi_is_not_artist():
    p = page(
        [(M, 0.2, "CEULEN. See Janssens."), (M, 0.22, "CEZANNE, Paut. French; born 1839.")],
        *notice(0.3, "STILL LIFE"),
    )
    s = seg(p)
    assert s.renvois == 1 and s.notices[0].artist.name.startswith("CEZANNE")
    p = page([(M, 0.2, "CORREGGIO; real name Antonio Allegri. Italian; born 1494.")])
    assert len(seg(p).headings) == 1


def test_split_header_paired_by_height_and_exact_excerpts():
    p = page(
        [(M, 0.40, "HOMER,")],  # marge : précède la colonne dans le flux
        *notice(0.10, "THE FORGE"),
        col(0.40, "WinsLow. American; born 1836."),
        *notice(0.45, "CANNON ROCK"),
    )
    a, b = seg(p).notices
    assert a.artist is None and b.artist.text == "HOMER, WinsLow. American; born 1836."
    got = attrs(b, p)
    assert got["artist"]["text"] == "HOMER," and got["artist_given"]["text"] == "WinsLow"
    assert got["artist"]["value"] == "WinsLow HOMER"


@pytest.mark.parametrize(
    "title",
    [
        "WALT WHITMAN. (1819-1892; American poet.) Life-size.",
        "HENRY CLAY. (1777-1852; American statesman.)",
        "CASTLE OF SAN SERVANDO, TOLEDO. A valley",
        "CHALE CHURCH, ISLE OF WIGHT, ENGLAND.",
    ],
)
def test_work_title_is_not_an_artist(title):
    p = page([(M, 0.1, "Gallery")], col(0.2, title, PROSE), col(0.3, DIMS))
    s = seg(p)
    assert not s.headings and len(s.notices) == 1 and s.notices[0].title


def test_running_head_conflict_keeps_artist():
    p = page(
        [(0.45, 0.05, "METSU — MICHEL")],
        [(M, 0.2, "MEYER, Simon. German; born 1800.")],
        *notice(0.3, "THE LETTER"),
    )
    q = page(
        [(M, 0.2, "METSU, Gabriel. Dutch; born 1630 at Leyden.")],
        [(M, 0.4, "MICHEL, Georges. French; born 1763.")],
    )
    (n,) = seg(p, q).notices
    assert n.flags == [] and n.artist.name.startswith("MEYER")  # « MEY » dans l'intervalle
    p = page(
        [(0.45, 0.05, "METSU — MICHEL")],
        [(M, 0.2, "DOSSI, Dosso. Italian; born 1479.")],
        *notice(0.3, "THE LETTER"),
    )
    (n,) = seg(p, q).notices
    assert n.flags == ["artist_heading_conflict"] and n.artist.name.startswith("DOSSI")
    assert not ia.heading_compatible("HOMER", ("METSU", "MICHEL"))
    assert ia.heading_compatible("McENTEE", ("MACCAMERON", "MADRAZO"))


@pytest.mark.parametrize(
    "credit", ["Gift of John Doe, rg1t.", ", Gift of John Doe, 1900.", "Gift of John Doe."]
)
def test_next_title_closes_notice_with_unread_credit(credit):
    p = page(*notice(0.1, "THE WHALE SHIP", credit), *notice(0.3, "THE GRAND CANAL, VENICE"))
    assert [n.title.text for n in seg(p).notices] == ["THE WHALE SHIP", "THE GRAND CANAL, VENICE"]


def test_second_dimensions_without_title_is_one_notice_with_title_is_flagged():
    p = page(col(0.1, f"THE SAINTS. {PROSE}", "Left panel: H. 10 in. W. 5 in.", DIMS))
    (n,) = seg(p).notices
    assert n.flags == []
    p = page(col(0.1, f"THE HILL. {PROSE}", DIMS, "Thee GATHER", "THE OTHER WORK", DIMS))
    (n,) = seg(p).notices
    assert "segmentation_uncertain" in n.flags


def test_signature_is_not_a_title():
    p = page(col(0.1, f"THE HILL. {PROSE}", DIMS, "Signed: D. BAIXE-", "RAS 1886."))
    assert len(seg(p).notices) == 1


def test_biography_tail_not_in_notice():
    p = page(
        [(M, 0.1, "KOEKKOEK, Barend. Dutch; born 1803.")],
        col(0.15, "1674. Traveled in his youth."),
        col(0.20, "burg; died 1862 at Cleves."),
        col(0.25, "Pupil of his father."),
        *notice(0.3, "WINTER LANDSCAPE"),
    )
    (n,) = seg(p).notices
    assert n.title.text == "WINTER LANDSCAPE" and n.lines[0][2].text.startswith("WINTER")


def test_multiline_title_margin_code_and_missing_title():
    p = page(
        col(
            0.1,
            "SEARCHLIGHT, HARBOR ENTRANCE, SANTIAGO",
            "DE CUBA. In the foreground is the terrace of an old fort.",
        )
    )
    (n,) = seg(p).notices
    t = attrs(n, p)["title"]
    assert t["value"] == "SEARCHLIGHT, HARBOR ENTRANCE, SANTIAGO DE CUBA" and "\n" in t["text"]
    p = page(col(0.1, f"M261-4 YOUNG GIRL PEELING APPLES. {PROSE}"))
    assert attrs(seg(p).notices[0], p)["title"]["text"] == "YOUNG GIRL PEELING APPLES"
    for bad in (DIMS, "1674. Traveled in his youth.", "B83-1 and others, see the list."):
        (n,) = seg(page(col(0.1, bad, PROSE))).notices
        assert n.title is None and "title_missing" in n.flags


def test_page_break_continuation_joins_previous_notice():
    p = page(col(0.8, f"THE HILL. {PROSE}"))
    q = page(
        col(0.1, "and the sky is pale copper color all around.", DIMS, "Gift of John Doe, 1900.")
    )
    (n,) = seg(p, q).notices
    assert n.title.text == "THE HILL" and n.credit


def test_plate_captions_ignored():
    plate = page([(0.4, 0.8, "THE NATIVITY"), (0.4, 0.82, "BY FRA ANGELICO")])
    p = page(
        col(0.1, f"THE HILL. {PROSE}"),
        [(0.3, 0.3, "ADORATION OF THE KINGS"), (0.3, 0.32, "BY QUENTIN MASSYS")],
        col(0.4, DIMS),
        col(0.45, "Gift of John Doe, 1900."),
    )
    (n,) = seg(plate, p).notices
    assert not any("MASSYS" in ln.text or "ADORATION" in ln.text for _, _, ln in n.lines)


def test_flags_make_links_unresolved_and_no_analysis_is_counted(tmp_path):
    words = lambda y, t: (  # noqa: E731
        "<PARAGRAPH><LINE>"
        + "".join(
            f'<WORD coords="{210 + 30 * i},{y + 12},{235 + 30 * i},{y}">{w}</WORD>'
            for i, w in enumerate(t.split())
        )
        + "</LINE></PARAGRAPH>"
    )
    body = "".join(
        words(y, t)
        for y, t in (
            (100, "THE HILL."),
            (130, DIMS),
            (160, "Gift of John Doe, 1900."),
            (300, "1674. " + PROSE),
        )
    )
    xml = f'<x><OBJECT width="1000" height="1000">{body}</OBJECT></x>'.encode()

    def opener(url, headers):
        return 200, {}, xml if url.endswith("_djvu.xml") else json.dumps(META).encode()

    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    rep = ia.build_ia_volume(cfg(), client, out, root=ROOT, refs=[ref("1", BIG)])
    assert rep["flags"] == {"title_missing": 1} and rep["links_unresolved"] == 1
    assert rep["spans_no_analysis"] == 1
    arts = export.read_jsonl(out / "artworks.jsonl", ArtworkRef)
    assert arts[1].title == "" and arts[1].resolution.reason.startswith("[title_missing]")
    assert len(review.ia_notices_items(out)) == 1


# --- relecture indépendante ---------------------------------------------------------------------


def test_year_ending_title_partial_lowercase_title_and_dims_h():
    for first, want in (
        (f"FRIEDLAND, 1807. (On June 14) {PROSE}", "FRIEDLAND, 1807"),
        (f"THE CALMADY CHILDREN, also called NATURE. {PROSE}", "THE CALMADY CHILDREN"),
        ("BERMUDA.", "BERMUDA"),
        (f"LANDSCAPE;SPRING. {PROSE}", "LANDSCAPE;SPRING"),
    ):
        (n,) = seg(page(col(0.1, first, "H. 15 in. W. 21 in. Water color.", PROSE))).notices
        assert n.title.text == want
    p = page(col(0.1, f"THE HILL. {PROSE}", DIMS, "BASTIDA 1906."))
    assert [n.title.text for n in seg(p).notices] == ["THE HILL"]


@pytest.mark.parametrize(
    "first_block", ["Twelve panels of heads and", "Pp PoreceMETERY OF EL VIETTA"]
)
def test_block_before_dimensions_is_not_biography(first_block):
    p = page(
        [(M, 0.1, "DUBOIS, Paul. French; born 1830 at Paris.")],
        col(0.15, "He studied in Paris."),
        col(0.20, first_block, PROSE),
        col(0.30, DIMS),
        col(0.35, "Gift of John Doe, 1900."),
    )
    s = seg(p)
    (n,) = s.notices
    assert n.lines[0][2].text == first_block and n.credit and "title_missing" in n.flags
    assert [t for _, t in s.bio_blocks] == [["He studied in Paris."]]


def test_tolerant_credit_signature_and_list():
    (n,) = seg(page(*notice(0.1, "THE HILL", "Beauest of John Doe, 1900."))).notices
    assert n.credit
    p = page(
        [(M, 0.05, "COSTA, Lorenzo. Italian; born 1460 at Ferrara.")],
        col(0.1, f"THREE SAINTS. {PROSE}"),
        col(0.15, DIMS),
        col(0.2, "L-COSTA-F."),
        col(0.25, "Gift of John Doe, 1900."),
    )
    (n,) = seg(p).notices
    assert n.title.text == "THREE SAINTS" and n.credit
    p = page(
        col(0.1, "EDWARD KELLOGG."),
        col(0.15, "MRS. KELLOGG."),
        col(0.2, "GARDINER SPRING."),
        col(0.3, "Portraits of four members of the same family."),
    )
    assert any("segmentation_uncertain" in n.flags for n in seg(p).notices)


def test_attribution_qualifier_is_kept_until_next_heading():
    p = page(
        [(M, 0.05, "GIOTTO DI BONDONE. Italian; born 1266.")],
        *notice(0.1, "THE FIRST"),
        col(0.2, "SCHOOL OF GIOTTO."),
        *notice(0.25, "THE EPIPHANY"),
        *notice(0.35, "THE THIRD"),
        [(M, 0.45, "GIORGIONE. Italian; born 1478.")],
        *notice(0.5, "THE LAST"),
    )
    a, b, c, d = seg(p).notices
    assert [("attribution_qualified" in n.flags) for n in (a, b, c, d)] == [
        False,
        True,
        True,
        False,
    ]
    assert attrs(b, p)["attribution_qualifier"]["text"] == "SCHOOL OF GIOTTO."
    assert b.title.text == "THE EPIPHANY"


def test_unreadable_heading_does_not_keep_previous_artist():
    p = page(
        [(M, 0.05, "DOSSI, Dosso. Italian; born 1479.")],
        *notice(0.1, "THE FIRST"),
        [(M, 0.2, "| e a Dou. a Dow), Geete Dutch; born 1613")],
        *notice(0.25, "PORTRAIT OF THE ARTIST"),
    )
    _, b = seg(p).notices
    assert b.flags == ["artist_heading_conflict"] and not b.artist.name.startswith("DOSSI")


def test_title_counter_evidence_only_abstains():
    def art(n, title, status):
        return ArtworkRef(
            id=f"a{n}",
            artwork_local_id=f"v#{n}",
            title=title,
            artist_heading="FRERE",
            resolution=ia.Resolution(
                status=status, candidates=["met:1"] if status == "resolved" else []
            ),
        )

    r = ref("1", BIG).model_copy(update={"title": "Jerusalem from the Mount of Olives"})
    arts = [
        art(1, "CAIRO; EVENING", "resolved"),
        art(2, "JERUSALEM FROM THE ENVIRONS", "unresolved"),
    ]
    assert ia.title_counter_evidence(arts, {"met:1": r}) == 1
    assert (
        arts[0].resolution.status == "unresolved" and "titre contraire" in arts[0].resolution.reason
    )
    assert arts[1].resolution.status == "unresolved"
