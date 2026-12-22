"""Gravure : catalogue_display AIC, résolution E0 des estampes, voie ia_djvu_numbered (hors ligne).

Fixtures : objets AIC réduits (champs de l'API, données CC0 ; l'objet 900001 et 900002 sont
synthétiques) et un djvu.xml construit à la volée avec quelques lignes de Delteil, t. 2 (1907,
domaine public) ; aucun accès réseau.
"""

import bz2
import io
import json
import tarfile
from pathlib import Path
from xml.sax.saxutils import escape

from lesternowak import export, review
from lesternowak import ia_djvu as ia
from lesternowak import ia_numbered as nb
from lesternowak import referentials as rf
from lesternowak.alto import AltoPage, Block, Line
from lesternowak.models import ArtworkRef, Link, LinkStatus, Span

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config/catalogues/delteil-1907-meryon.yaml"
AIC = json.loads((ROOT / "tests/fixtures/aic/meryon_objects.json").read_text("utf-8"))
META = {
    "metadata": {"title": "Le peintre-graveur illustré", "creator": ["Delteil, Loys, 1869-1927"]}
}


def refs() -> list[rf.ReferenceArtwork]:
    return [rf.aic_to_ref(o, "2026-12-14T00:00:00+00:00") for o in AIC]


# --- catalogue_display -------------------------------------------------------------------------


def test_parse_catalogue_display_separates_catalogue_number_and_state():
    html = (
        "<p>Burty 45</p><p>Delteil &amp; Wright 31 VI/IX</p><p>Delteil 31 VI/IX</p>"
        "<p>Bartsch XV.22.1</p><p>Delteil 1748 I/III</p><p>texte libre sans numero</p>"
    )
    got = [(c["catalogue"], c["number"], c["state"]) for c in rf.parse_catalogue_display(html)]
    assert ("Delteil", "31", "VI/IX") in got
    assert ("Delteil & Wright", "31", "VI/IX") in got  # autre ouvrage : nom distinct
    assert ("Bartsch", "XV.22.1", "") in got
    assert ("Delteil", "1748", "I/III") in got
    assert ("Burty", "45", "") in got
    assert len(got) == 5  # la ligne sans numéro est ignorée


def test_aic_image_only_when_public_domain():
    pd, non_pd = refs()[0], refs()[3]
    assert pd.image_url.endswith("/img-7711/full/843,/0/default.jpg") and pd.image_license == "cc0"
    assert non_pd.image_url == "" and non_pd.image_license == "unknown"
    assert pd.collection_url == "https://www.artic.edu/artworks/7711"
    assert pd.object_type == "Print" and "Delteil 31" in pd.catalogue_display


# --- résolution E0 -----------------------------------------------------------------------------


def test_resolve_print_unique_ambiguous_none():
    r = rf.resolve_print("Delteil", "Meryon", "53", refs())
    assert r["status"] == "resolved" and r["candidates"] == ["aic:63846"]
    assert r["states"]["aic:63846"] == ["V/VI"]  # l'état n'est pas dans la clé
    r = rf.resolve_print("Delteil", "Meryon", "31", refs())
    assert r["status"] == "ambiguous" and set(r["candidates"]) == {"aic:7711", "aic:53925"}
    r = rf.resolve_print("Delteil", "Meryon", "99", refs())
    assert r["status"] == "unresolved" and r["candidates"] == []


def test_resolve_print_requires_artist_and_exact_catalogue():
    # « Delteil 32 » existe, mais pour un autre artiste : aucune résolution
    assert rf.resolve_print("Delteil", "Meryon", "32", refs())["status"] == "unresolved"
    # « Delteil & Wright 31 » n'est jamais pris pour « Delteil 31 » : numéro 22 absent ici
    only_wright = [
        rf.aic_to_ref({**AIC[0], "catalogue_display": "<p>Delteil & Wright 40 I/I</p>"}, "")
    ]
    assert rf.resolve_print("Delteil", "Meryon", "40", only_wright)["status"] == "unresolved"


def test_iter_aic_dump_streams_and_filters(tmp_path):
    p = tmp_path / "dump.tar.bz2"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for o in AIC:
            raw = json.dumps(o).encode()
            ti = tarfile.TarInfo(f"artic-api-data/json/artworks/{o['id']}.json")
            ti.size = len(raw)
            t.addfile(ti, io.BytesIO(raw))
        ti = tarfile.TarInfo("artic-api-data/json/agents/1.json")
        ti.size = 2
        t.addfile(ti, io.BytesIO(b"{}"))
    p.write_bytes(bz2.compress(buf.getvalue()))
    got = list(rf.iter_aic_dump(p, (b"Meryon", b"Delteil")))
    assert {o["id"] for o in got} == {7711, 53925, 63846, 900001}
    stats = rf.build_aic("Delteil", "Meryon", cache_dir=tmp_path / "ref", dump=p)
    assert stats["fetched"] == 4 and stats["requests"] == 0 and stats["with_image"] == 3
    assert (tmp_path / "ref" / "aic-meryon.jsonl").exists()


# --- segmentation ------------------------------------------------------------------------------

PAGES = [
    [  # vue 1 : notices 31, 32 puis trou (33 absent), 35 ; « IIe SECTION » ferme la notice
        ["31. — LA POMPE NOTRE-DAME"],
        ["(L. cuivre 0,252 millim. H. 0,172)"],
        ["(Cat. Ph. Burty, n° 45 — 6 états décrits)."],
        ["Etat. A l'eau-forte pure, avant toute lettre et avant de nombreux travaux, dans l'eau."],
        ["— Plus avancé, mais non terminé ; le cuivre est réduit. Les travaux dans l'eau vont."],
        ["VENTES : Soleil (1872), 4e état, 61 fr. ; Niel (1873), 2e état, 146 fr."],
        ["M. Macgeorge possède trois dessins de Meryon, représentant la Pompe Notre-Dame."],
        ["32. — LA PETITE POMPE"],
        ["(H. cuivre, 0,108 millim. L. 0,080)"],
        ["Cette eau-forte a été exposée deux fois au Salon, mais l'estampe reste très rare."],
        ["l/' 34."],
        ["- L'ABSIDE DE NOTRE-DAME"],
        ["(L. 0,289 millim. H. 0,150)"],
        ["Texte de la notice dont le numéro précède un trou de la numérotation, assez long."],
        ["35. -^ L'ESPERANCE"],
        ["Vers destinés à accompagner le pont-au-change, gravés dans la marge de la planche."],
        ["IIe SECTION"],
        ["VUES DIVERSES"],
        ["Texte de section qui ne doit être rattaché à aucune notice, même assez long."],
    ],
    [  # vue 2 : 12 hors séquence (rejeté) après 36 ; 17-A suffixe
        ["36. — LA MORGUE"],
        ["Les corps sont exposés sur les dalles de la morgue, d'après la gravure de Meryon."],
        ["12. — NOUVEAU TITRE HORS SEQUENCE"],
        ["Ce texte suit un en-tête hors séquence et ne doit pas aller à la notice 36."],
        ["37-A. — CHARLES MERYON, par F. BRACQUEMOND"],
        ["Portrait de Meryon gravé par Bracquemond, tirage à petit nombre d'épreuves."],
    ],
]


def djvu_xml(pages: list[list[list[str]]]) -> bytes:
    out = ['<?xml version="1.0" encoding="UTF-8"?><DjVuXML><BODY>']
    for page in pages:
        out.append('<OBJECT width="1000" height="1500"><HIDDENTEXT><PAGECOLUMN><REGION>')
        y = 60
        for para in page:
            out.append("<PARAGRAPH>")
            for line in para:
                out.append("<LINE>")
                x = 50
                for w in line.split():
                    out.append(
                        f'<WORD coords="{x},{y + 30},{x + 8 * len(w)},{y}">{escape(w)}</WORD>'
                    )
                    x += 8 * len(w) + 10
                out.append("</LINE>")
                y += 40
            out.append("</PARAGRAPH>")
            y += 20
        out.append("</REGION></PAGECOLUMN></HIDDENTEXT></OBJECT>")
    out.append("</BODY></DjVuXML>")
    return "".join(out).encode()


def cfg() -> nb.NumberedConfig:
    c = nb.load_numbered_config(CFG_PATH)
    c.first_page, c.last_page, c.first_number = 1, 2, 31
    return c


def test_sequence_validation_gap_suffix_and_rejected_header():
    pages = ia.parse_djvu(djvu_xml(PAGES))
    entries, rejected = nb.segment_numbered(pages, cfg())
    assert [e.label for e in entries] == ["31", "32", "34", "35", "36", "37-A"]
    assert nb.missing_numbers(entries) == [33]
    assert [e.followed_by_gap for e in entries][:3] == [False, True, False]  # 32 -> 34
    assert [r["number"] for r in rejected] == [12]
    assert entries[4].rejected_after  # 36 : en-tête hors séquence derrière lui
    assert entries[2].title == "L'ABSIDE DE NOTRE-DAME"  # numéro seul + titre au bloc suivant
    assert entries[3].title == "-^ L'ESPERANCE"[3:] or "ESPERANCE" in entries[3].title
    # texte de section écarté : aucune notice ne contient « section » ni le texte hors séquence
    allbody = " ".join(pages[pi].text[b.start : b.end] for e in entries for pi, _, b in e.body)
    assert "VUES DIVERSES" not in allbody and "ne doit pas aller" not in allbody
    for e in entries:  # offsets exacts du numéro et du titre
        assert pages[e.page].text[e.num_span[0] : e.num_span[1]].startswith(str(e.number))


def test_block_classification():
    c = cfg()
    assert nb.classify_blocks(c, "VENTES : Soleil (1872), 4e état", False) == "sales"
    assert nb.classify_blocks(c, "Etat. A l'eau-forte pure, avant toute lettre", False) == "state"
    assert nb.classify_blocks(c, "— Plus avancé, mais non terminé ; le cuivre", False) == "state"
    assert nb.classify_blocks(c, "(H. cuivre, 0,108 millim. L. 0,080)", True) == "header"
    assert nb.classify_blocks(c, "M. Macgeorge possède trois dessins de Meryon.", False) == (
        "commentary"
    )


# --- volume de bout en bout (hors ligne) -------------------------------------------------------


def build(tmp_path, refs_):
    body = djvu_xml(PAGES)

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "slice"
    return nb.build_numbered_volume(cfg(), client, out, root=ROOT, refs=refs_), out


def test_build_volume_links_resolution_and_image_rights(tmp_path):
    rep, out = build(tmp_path, refs())
    assert rep["notices"] == 6 and rep["missing_numbers"] == [33]
    arts = {a.catalogue_number: a for a in export.read_jsonl(out / "artworks.jsonl", ArtworkRef)}
    assert arts["31"].resolution.status == "ambiguous"  # 2 objets AIC : tous gardés, aucun choisi
    assert {e["ref_id"] for e in arts["31"].external_ids} == {"aic:7711", "aic:53925"}
    assert arts["35"].resolution.status == "resolved"  # un seul objet, mais non domaine public
    assert arts["32"].resolution.status == "unresolved"  # Rembrandt « Delteil 32 » refusé
    a36 = next(a for a in arts.values() if "(36?)" in (a.local_label or ""))
    assert a36.resolution.reason.startswith("[numérotation suspecte]")
    assert a36.catalogue_number == "" and "numbering_suspect" in a36.flags
    spans = {s.id: s for s in export.read_jsonl(out / "spans.jsonl", Span)}
    links = export.read_jsonl(out / "links.jsonl", Link)
    by_art = {}
    for lk in links:
        by_art.setdefault(lk.artwork_id, []).append(lk)
    # notice 32 suivie d'un trou : liens unresolved ; notice 31 : proposés (états, commentaire)
    assert {lk.status for lk in by_art[arts["32"].id]} == {LinkStatus.unresolved}
    l31 = by_art[arts["31"].id]
    assert l31 and {lk.status for lk in l31} == {LinkStatus.machine_proposed}
    kinds = {spans[lk.span_id].section_label.split(" · ")[1] for lk in l31}
    assert kinds == {"state", "commentary"}  # en-tête et ventes conservés mais non liés
    assert any(s.section_label.endswith("sales") for s in spans.values())

    # droits d'image : unknown tant que l'objet AIC n'est ni unique ni domaine public
    def img(lk):
        return {r.decision.value for r in lk.rights if r.asset == "images"}

    assert img(l31[0]) == {"unknown"}  # ambigu
    assert img(by_art[arts["35"].id][0]) == {"unknown"}  # unique mais non PD
    # texte exact : chaque passage est un extrait de la page
    pages = ia.parse_djvu(djvu_xml(PAGES))
    for sp in spans.values():
        pg = next(i for i, p in enumerate(pages) if sp.text in p.text)
        assert pages[pg].text[sp.char_start : sp.char_end] == sp.text


def test_unique_public_domain_gets_image_and_pilot_item(tmp_path):
    only53 = [r for r in refs() if r.external_id == "63846"]
    pages = [
        [
            *PAGES[0][:0],
            ["53. — L'ANCIEN LOUVRE, d'après une peinture de ZEEMAN"],
            ["Etat. A l'eau-forte pure, avant le ciel, avant le T. C. et de nombreux travaux."],
            ["Collection de M. Gerbeau, épreuve avec la mention manuscrite, très belle."],
        ]
    ]
    body = djvu_xml(pages)

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    c = cfg()
    c.first_page, c.last_page, c.first_number = 1, 1, 53
    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "s"
    rep = nb.build_numbered_volume(c, client, out, root=ROOT, refs=only53)
    assert rep["resolution_E0"] == {"resolved": 1} and rep["resolved_with_pd_image"] == 1
    items = review.ADAPTERS["ia-numbered"](out)
    kinds = sorted(i.kind for i in items)
    assert kinds == ["identity", "passage_link", "passage_link"]
    it = next(i for i in items if i.kind == "identity")
    assert it.artwork.catalogue_number == "Delteil 53"
    assert it.artwork.collection_url == "https://www.artic.edu/artworks/63846"
    assert it.artwork.image_display_allowed and it.artwork.image_url.startswith(
        "https://www.artic.edu/iiif/2/9a6183e2"
    )
    assert all(i.passage.text and i.source.url.startswith("https://archive.org/") for i in items)
    # les décisions d'image portent l'URL des conditions AIC
    lk = export.read_jsonl(out / "links.jsonl", Link)[0]
    assert {r.evidence_url for r in lk.rights if r.asset == "images"} == {nb.AIC_TERMS}


# --- numéros douteux, notices doubles, aveugle, qualité OCR ------------------------------------


def build_pages(tmp_path, pages, first, last, refs_):
    body = djvu_xml(pages)

    def opener(url, headers):
        return 200, {}, body if url.endswith("_djvu.xml") else json.dumps(META).encode()

    c = cfg()
    c.first_page, c.last_page, c.first_number = 1, len(pages), first
    client = ia.IAClient(tmp_path / "cache", opener=opener, sleep=lambda s: None)
    out = tmp_path / "s"
    return nb.build_numbered_volume(c, client, out, root=ROOT, refs=refs_), out


def test_duplicate_number_makes_both_notices_suspect_without_asserted_number(tmp_path):
    long_txt = "Texte de commentaire assez long pour devenir un passage de la notice courante."
    pages = [
        [
            ["61. — LE PONT"],
            [long_txt],
            ["63. — PLAN DU COMBAT DE SINOPE"],  # en réalité la notice 62, lue « 63 »
            [long_txt + " Sinope."],
            ["63. — COUVERTURE DU VOYAGE A LA NOUVELLE-ZELANDE"],  # la vraie 63
            [long_txt + " Zelande."],
            ["64. — LE SUIVANT"],
            [long_txt + " Suivant."],
        ]
    ]
    rep, out = build_pages(tmp_path, pages, 61, 64, refs())
    arts = export.read_jsonl(out / "artworks.jsonl", ArtworkRef)
    assert rep["notices"] == 4 and rep["notices_numbering_suspect"] == 2
    assert rep["numbering_suspect_numbers"] == [63]
    assert rep["missing_numbers"] == [62]
    assert [e["title"] for e in rep["numbering_suspect_entries"]] == [
        "PLAN DU COMBAT DE SINOPE",
        "COUVERTURE DU VOYAGE A LA NOUVELLE-ZELANDE",
    ]
    sus = [a for a in arts if "numbering_suspect" in a.flags]
    assert len(sus) == 2 and len({a.id for a in arts}) == 4
    for a in sus:
        assert a.catalogue_number == "" and "catalogue_number_not_asserted" in a.flags
        assert a.resolution.status == "unresolved" and a.external_ids == []
        num = next(x for x in a.local_attributes if x["kind"].startswith("catalogue_number"))
        assert num["kind"] == "catalogue_number_unreliable" and num["value"]["number"] is None
    links = export.read_jsonl(out / "links.jsonl", Link)
    by_art = {a.id: [lk for lk in links if lk.artwork_id == a.id] for a in sus}
    assert all(v and {lk.status for lk in v} == {LinkStatus.unresolved} for v in by_art.values())
    assert rep["resolution_E0"].get("resolved", 0) == 0


def test_double_and_suffixed_notices_never_resolved_and_key_not_concatenated(tmp_path):
    long_txt = "Texte de commentaire assez long pour devenir un passage de la notice courante."
    pages = [
        [
            ["17. — LE PONT"],
            [long_txt],
            ["17-A. — LE PONT, VARIANTE"],
            [long_txt + " A."],
            ["18-19. — LES DEUX PIECES"],
            [long_txt + " Double."],
        ]
    ]
    synthetic = [r for r in refs() if r.external_id == "900001"]
    # même si le référentiel contenait « 1819 » ou « 17A », la notice n'est pas résolue
    for r in synthetic:
        r.other_numbers = [
            rf.OtherNumber(scheme="Delteil", value="1819", state="", source="test"),
            rf.OtherNumber(scheme="Delteil", value="17A", state="", source="test"),
        ]
    rep, out = build_pages(tmp_path, pages, 17, 19, synthetic)
    arts = {a.catalogue_number: a for a in export.read_jsonl(out / "artworks.jsonl", ArtworkRef)}
    for label in ("17-A", "18-19"):
        assert arts[label].resolution.status == "unresolved"
        assert arts[label].resolution.reason.startswith("[notice double ou suffixée]")
        assert arts[label].external_ids == []
    assert rep["resolution_E0"].get("resolved", 0) == 0


def test_blind_item_exposes_neither_proposal_nor_hints(tmp_path):
    only53 = [r for r in refs() if r.external_id == "63846"]
    pages = [
        [
            ["53. — L'ANCIEN LOUVRE, d'après une peinture de ZEEMAN"],
            ["Etat. A l'eau-forte pure, avant le ciel, avant le T. C. et de nombreux travaux."],
            ["Collection de M. Gerbeau, épreuve avec la mention manuscrite, très belle."],
        ]
    ]
    _, out = build_pages(tmp_path, pages, 53, 53, only53)
    items = review.ADAPTERS["ia-numbered"](out)
    assert {i.kind for i in items} == {"identity", "passage_link"}
    assert all("aic:63846" in json.dumps(i.model_dump(mode="json")) for i in items)  # sanity
    queue = review.build_queue(items, 1.0, 1)
    assert queue and all(i.blind and i.proposal is None for i in queue)
    ident_title = next(i for i in items if i.kind == "identity").artwork.title
    assert " = " in ident_title
    for i in queue:
        blob = json.dumps(i.model_dump(mode="json"), ensure_ascii=False)
        for forbidden in ("aic:", "63846", "artic.edu", "aic_ref_id", "aic_candidates"):
            assert forbidden not in blob, (i.kind, forbidden)
        assert "resolution" not in i.artwork.other_ids
        assert i.artwork.image_url is None and not i.artwork.image_display_allowed
        assert i.artwork.collection_url is None
        if i.kind == "identity":
            assert " = " not in i.artwork.title and i.artwork.title == ident_title.split(" = ")[0]


def test_unreadable_ocr_fragment_kept_with_flag_but_not_linked(tmp_path):
    junk = ",'S^.'Z(emanficitr. iralic tr de' leon de VyI de^ottredani"
    good = "Meryon grava cette planche d'après un croquis fait pendant son voyage en Océanie."
    pages = [[["13. — LA PLANCHE"], [good], [junk], ["Sans signature (1850), 2e état."]]]
    _, out = build_pages(tmp_path, pages, 13, 13, refs())
    spans = {s.text: s for s in export.read_jsonl(out / "spans.jsonl", Span)}
    assert spans[junk].quality_flag is not None  # gardé, signalé
    assert spans[good].quality_flag is None
    linked = {s.id for s in spans.values()} & {
        lk.span_id for lk in export.read_jsonl(out / "links.jsonl", Link)
    }
    assert spans[junk].id not in linked and spans[good].id in linked
    assert nb.token_plausibility(good) > 0.9 and nb.token_plausibility(junk) < 0.55


def test_iter_aic_dump_finds_escaped_accented_artist(tmp_path):
    obj = {"id": 1, "artist_title": "Léon Bonnat", "catalogue_display": "<p>Delteil 3</p>"}
    p = tmp_path / "d.tar.bz2"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, raw in (
            ("a/json/artworks/1.json", json.dumps(obj, ensure_ascii=True).encode()),
            ("a/json/artworks/2.json", json.dumps({**obj, "id": 2}, ensure_ascii=False).encode()),
        ):
            ti = tarfile.TarInfo(name)
            ti.size = len(raw)
            t.addfile(ti, io.BytesIO(raw))
    p.write_bytes(bz2.compress(buf.getvalue()))
    assert b"L\\u00e9on" in json.dumps(obj, ensure_ascii=True).encode()
    got = list(rf.iter_aic_dump(p, ("Léon".encode(), b"Delteil")))
    assert {o["id"] for o in got} == {1, 2}


# --- reprise de la séquence, grands numéros, notice anormale ------------------------------------


def numbered(numbers, first=1, last=0):
    pages = ia.parse_djvu(djvu_xml([[[f"{n}. — PLANCHE DE TEST"] for n in numbers]]))
    c = cfg()
    c.first_page, c.last_page, c.first_number, c.last_number = 1, 1, first, last
    return nb.segment_numbered(pages, c)


def test_resync_after_swapped_block_never_duplicates():
    # pages inversées : 11-13 imprimés avant 4-6, puis la suite ; « 2 » isolé est du bruit
    entries, _ = numbered([1, 2, 3, 11, 12, 13, 2, 4, 5, 6, 14, 15, 16])
    assert [e.number for e in entries] == [1, 2, 3, 11, 12, 13, 4, 5, 6, 14, 15, 16]
    assert [e.number for e in entries if e.resync] == [11, 13, 4, 14]  # zone ambiguë
    assert nb.missing_numbers(entries) == [7, 8, 9, 10]
    assert entries[2].followed_by_gap  # 3 -> 11 : 7 à 10 ne sont nulle part
    assert not entries[5].followed_by_gap  # 13 -> 4 : retour en arrière, pas un trou
    assert entries[8].followed_by_gap  # 6 -> 14


def test_resync_needs_confirmation_and_ignores_serial_misreads():
    entries, _ = numbered([1, 2, 3, 40, 4, 5])
    assert [e.number for e in entries] == [1, 2, 3, 4, 5]
    # 30, 33, 34, 35 lus 80, 83, 84, 85 : la séquence courante reprend, pas de saut
    entries, _ = numbered([28, 29, 80, 31, 32, 83, 84, 85, 36, 37], first=28)
    assert [e.number for e in entries] == [28, 29, 31, 32, 36, 37]
    # une année suivie d'années n'est pas un numéro de notice
    entries, _ = numbered([1, 2, 1840, 1841, 1842], last=300)
    assert [e.number for e in entries] == [1, 2]


def test_four_digit_numbers_with_daumier_config():
    c = nb.load_numbered_config(ROOT / "config/catalogues/delteil-1926-daumier.yaml")
    for n in ("999", "1004"):
        assert c.header_inline.match(f"{n}. — LE BOEUF GRAS")["num"] == n
    assert c.header_number_only.match("1011.")["num"] == "1011"


def test_abnormal_passage_count_is_unresolved(tmp_path):
    text = "Texte de commentaire assez long pour devenir un passage de la notice courante."
    pages = [
        [["31. — PREMIERE PLANCHE"], [text], ["32. — DEUXIEME PLANCHE"], [text]]
        + [["33. — TROISIEME PLANCHE"]]
        + [[f"{text} Ligne {i}."] for i in range(41)]
    ]
    report, out = build_pages(tmp_path, pages, 31, 33, None)
    assert len(report["notices_abnormal_passages"]) == 1
    links = export.read_jsonl(out / "links.jsonl", Link)
    heavy = [lk for lk in links if lk.status == LinkStatus.unresolved]
    assert len(heavy) == 41 and "médiane" in heavy[0].evidence[0].explanation


# --- pages à deux colonnes ---------------------------------------------------------------------


def block(text: str, x: float, y: float, w: float = 0.3) -> Block:
    line = Line(text, (x, y, x + w, y + 0.01), (0, 0, 0, 0))
    return Block("b", line.bbox, [line])


def page(*blocks: Block) -> AltoPage:
    """Page synthétique : blocs dans l'ordre (fautif) de l'OCR, offsets posés."""
    pos = 0
    for b in blocks:
        ln = b.lines[0]
        b.start = ln.start = pos
        b.end = ln.end = pos + len(ln.text)
        pos = b.end + 2
    return AltoPage(
        1000, 1500, "djvu_pixel", list(blocks), [], "\n\n".join(b.lines[0].text for b in blocks)
    )


def bodies(entries: list[nb.Entry], pages: list[AltoPage]) -> dict[int, list[str]]:
    return {e.number: [pages[p].text[b.start : b.end] for p, _, b in e.body] for e in entries}


def state(n: int) -> str:
    return f"Etat. Avant la lettre, texte propre à la notice {n}."


def test_two_columns_grid_is_read_by_column_and_number_order():
    cfg = nb.load_numbered_config(CFG_PATH)
    cfg.first_page, cfg.first_number = 1, 31
    # OCR : les deux en-têtes du haut, puis toute la colonne gauche, puis la droite
    pages = [
        page(
            block("31. — LA POMPE", 0.1, 0.10),
            block("32. — LA PETITE POMPE", 0.55, 0.10),
            block(state(31), 0.08, 0.40),
            block("33. — LE PONT NEUF", 0.1, 0.55),
            block(state(33), 0.08, 0.85),
            block(state(32), 0.53, 0.40),
            block("34. — LA MORGUE", 0.55, 0.55),
            block(state(34), 0.53, 0.85),
        )
    ]
    entries, _ = nb.segment_numbered(pages, cfg)
    assert [e.number for e in entries] == [31, 32, 33, 34]
    assert bodies(entries, pages) == {n: [state(n)] for n in (31, 32, 33, 34)}
    assert not any(e.suspect or e.column_ambiguous for e in entries)


def test_text_across_both_columns_is_attached_to_neither():
    cfg = nb.load_numbered_config(CFG_PATH)
    cfg.first_page, cfg.first_number = 1, 31
    merged = "Etat. Avant la lettre. Fort rare. Etat. Avant la lettre. Fort rare."
    pages = [
        page(
            block("31. — LA POMPE", 0.1, 0.10),
            block("32. — LA PETITE POMPE", 0.55, 0.10),
            block("Planches 1 et 2 de la série, légende commune.", 0.3, 0.30, 0.4),
            block(state(31), 0.08, 0.40),
            block(state(32), 0.53, 0.40),
        )
    ]
    entries, _ = nb.segment_numbered(pages, cfg)
    assert bodies(entries, pages) == {31: [state(31)], 32: [state(32)]}
    assert not any(e.column_ambiguous for e in entries)  # légende : ne met rien en doute
    pages = [page(*pages[0].blocks, block(merged, 0.1, 0.60, 0.8))]  # états des deux colonnes
    entries, _ = nb.segment_numbered(pages, cfg)
    assert all(merged not in v for v in bodies(entries, pages).values())
    assert all(e.column_ambiguous for e in entries)


def test_two_state_columns_under_a_single_lateral_header_are_ambiguous():
    cfg = nb.load_numbered_config(CFG_PATH)
    cfg.first_page, cfg.first_number = 1, 31
    pages = [
        page(
            block("31. — LA PETITE POMPE", 0.65, 0.10, 0.25),
            block(state(30), 0.08, 0.60),
            block(state(31), 0.55, 0.60),
        )
    ]
    entries, _ = nb.segment_numbered(pages, cfg)
    assert [e.column_ambiguous for e in entries] == [True]
