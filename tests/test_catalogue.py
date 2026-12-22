"""Pipeline volume -> slice, hors ligne : serveur Gallica simulé, volume fictif de 7 vues."""

import html
import re
from pathlib import Path

import pytest
import yaml

from lesternowak import catalogue as cat
from lesternowak import export, review
from lesternowak import gallica as g
from lesternowak.alto import parse_alto
from lesternowak.models import Figure, Link, Span
from lesternowak.referentials import ReferenceArtwork

ARK = "bpt6kfake"
CFG = {
    "id": "fake-vol",
    "source": "gallica",
    "ark": ARK,
    "route": "gallica_alto",
    "type": "museum_catalogue",
    "language": "fre",
    "rights_sheet": "sheet.yaml",
    "referential": "louvre",
    "pages": {"mode": "auto", "max_pages": 50},
    "quality": {"min_letter_share": 0.6, "exempt": [r"^\s*H\.\s*[\d,. ]+-\s*L\."]},
    "segmentation": {
        "notice_start": r"^\s*(?P<number>\d{1,4})\s*\.\s+(?=\S)",
        "max_gap": 5,
        "first_max": 5,
        "artist_heading": r"^[A-Z][A-Z' -]{3,}\s*(?:\([^)]*\))?\s*\.?\s*$",
        "skip_lines": [r"^\s*\d{1,3}\s*$"],
        "caption_number": r"(?i)\bn[o°]\s*(?P<number>\d{1,4})\b",
    },
}
# vue k (2..7) : notice k-1 ; la vue 4 porte l'illustration et sa légende « No 3 »
PAGES = {
    1: [["CATALOGUE FICTIF"]],
    **{
        v: [[f"{v - 1}. Tableau numéro {v - 1}", f"Description du tableau {v - 1}."]]
        for v in range(2, 8)
    },
}
PAGES[2] = [["DUPONT (Jean)."], *PAGES[2], ["H. 0, 50. - L. 0, 65."]]
PAGES[5] = [["Suite de la notice précédente."], *PAGES[5]]


def alto_xml(blocks, illus=()):
    out = [
        '<alto xmlns="http://www.loc.gov/standards/alto/ns-v2#"><Description>'
        "<MeasurementUnit>pixel</MeasurementUnit></Description><Layout>"
        '<Page WIDTH="1000" HEIGHT="2000"><PrintSpace>'
    ]
    y = 100
    for b, lines in enumerate(blocks):
        out.append(
            f'<TextBlock ID="b{b}" HPOS="100" VPOS="{y}" WIDTH="800" HEIGHT="{50 * len(lines)}">'
        )
        for ln in lines:
            out.append(f'<TextLine HPOS="100" VPOS="{y}" WIDTH="800" HEIGHT="40">')
            for i, w in enumerate(ln.split()):
                out.append(
                    f'<String CONTENT="{html.escape(w)}" HPOS="{100 + 60 * i}" VPOS="{y}" '
                    'WIDTH="50" HEIGHT="40"/>'
                )
            out.append("</TextLine>")
            y += 50
        out.append("</TextBlock>")
        y += 60
    for h, v, w, hh in illus:
        out.append(f'<Illustration ID="i" HPOS="{h}" VPOS="{v}" WIDTH="{w}" HEIGHT="{hh}"/>')
    out.append("</PrintSpace></Page></Layout></alto>")
    return "".join(out).encode()


def server(alto_status=200, status403=False):
    calls = []

    def opener(url, headers):
        calls.append(url)
        if "OAIRecord" in url:
            return (
                200,
                {},
                (
                    b"<r xmlns:dc='http://purl.org/dc/elements/1.1/'><dc:title>Fictif</dc:title>"
                    b"<dc:creator>Auteur</dc:creator></r>"
                ),
            )
        if "Pagination" in url:
            pg = "".join(
                f"<page><numero>{'NP' if v == 1 else v - 1}</numero><ordre>{v}</ordre></page>"
                for v in range(1, 8)
            )
            return (
                200,
                {},
                f"<livre><structure><hasToc>false</hasToc></structure><pages>{pg}</pages></livre>".encode(),
            )
        if "manifest.json" in url:
            return 200, {}, b"{}"
        if url.endswith(".texteBrut"):
            pages = ["\n\n".join("\n".join(b) for b in PAGES[v]) for v in range(1, 8)]
            return 200, {}, "</BR>".join(p.replace("\n", "<br/>") for p in pages).encode()
        m = re.search(r"/f(\d+)/alto.xml", url)
        if m:
            if status403:
                return 403, {}, b"cf"
            if alto_status != 200:
                return alto_status, {}, b"{}"
            v = int(m.group(1))
            illus = [(200, 330, 600, 400)] if v == 4 else []
            blocks = PAGES[v] + ([["No 3"]] if v == 4 else [])
            return 200, {}, alto_xml(blocks, illus)
        return 404, {}, b""

    return opener, calls


@pytest.fixture
def env(tmp_path):
    (tmp_path / "sheet.yaml").write_text(
        yaml.safe_dump(
            [
                {
                    "id": "fake-vol",
                    "pd_status": True,
                    "pd_basis": "anonyme avant 1956",
                    "url": "http://x",
                }
            ]
        )
    )
    cfgp = tmp_path / "fake.yaml"
    cfgp.write_text(yaml.safe_dump(CFG))
    return tmp_path, cfgp


def run_build(env, opener, ref_index=None, sheet_status=None):
    tmp, cfgp = env
    if sheet_status is not None:
        (tmp / "sheet.yaml").write_text(
            yaml.safe_dump(
                [{"id": "fake-vol", "pd_status": sheet_status, "pd_basis": "x", "url": "http://x"}]
            )
        )
    client = g.GallicaClient(
        cache_root=tmp / "raw", limiter=g.Limiter(lambda: 0.0, lambda dt: None), opener=opener
    )
    cfg = cat.load_config(cfgp)
    rep = cat.build_volume(
        cfg, client, tmp / "out", root=tmp, ref_index=ref_index, log=lambda *_: None
    )
    return rep, tmp / "out", client


def test_build_notices_spans_links_figures(env):
    opener, _ = server()
    rep, out, _ = run_build(env, opener)
    assert rep["notices"] == 6 and rep["pages_alto"] == 6 and rep["alto_404"] == 0
    spans = export.read_jsonl(out / "spans.jsonl", Span)
    links = export.read_jsonl(out / "links.jsonl", Link)
    assert len(links) == len(spans) - 1 and all(s.text_fidelity == "ocr_raw" for s in spans)
    # offsets : text[start:end] == span.text sur la page canonique de l'ALTO mis en cache
    pages = {}
    for p in export.read_jsonl(out / "assets.jsonl", cat.SourceAsset):
        pages[p.id] = parse_alto(Path(p.local_path).read_bytes()).text
    for s in spans:
        assert pages[s.asset_id][s.char_start : s.char_end] == s.text
        ref = s.page_refs[0]
        assert ref.alignment == "verified" and ref.bbox and all(0 <= x <= 1 for x in ref.bbox)
    assert {lk.evidence[0].mechanism for lk in links} == {"notice_structure"}
    assert {lk.status for lk in links} == {"machine_proposed"}
    # la continuation de la vue 5 revient à la notice 3 ; l'intitulé d'artiste clôt la notice
    n3 = [s for s in spans if s.section_label == "notice 3"]
    assert any(s.text.startswith("Suite de la notice") for s in n3)
    arts = {a.catalogue_number: a for a in export.read_jsonl(out / "artworks.jsonl", cat.Artwork)}
    assert arts["1"].artist_heading == "DUPONT (Jean)." and arts["1"].local_label.startswith("1. ")
    assert arts["1"].artwork_local_id == "fake-vol#1"
    assert arts["1"].resolution.status == "unresolved"
    # figure de la vue 4 rattachée à la notice 3 par « No 3 » seulement
    figs = export.read_jsonl(out / "figures.jsonl", Figure)
    assert len(figs) == 1 and figs[0].linked_artwork_local_id == "fake-vol#3"
    assert figs[0].link_evidence[0].mechanism == "caption_number"
    assert "/800,/0/" in figs[0].image_url and figs[0].caption_span_id in {s.id for s in spans}
    # le texte de la légende n'est pas du texte de notice
    assert not any("No 3" in s.text for s in n3)


def test_rebuild_is_deterministic_and_cached(env):
    opener, calls = server()
    _, out, _ = run_build(env, opener)
    ids1 = [lk.id for lk in export.read_jsonl(out / "links.jsonl", Link)]
    n = len(calls)
    _, out, _ = run_build(env, opener)
    assert [lk.id for lk in export.read_jsonl(out / "links.jsonl", Link)] == ids1
    assert len(calls) == n  # tout vient du cache permanent


def test_rights_allowed_text_and_gallica_images(env):
    opener, _ = server()
    _, out, _ = run_build(env, opener, sheet_status=True)
    rights = export.read_jsonl(out / "rights.jsonl", cat.RightsDecision)
    assert {r.decision.value for r in rights if r.asset == "text"} == {"allow"}
    img = {r.action: r.decision.value for r in rights if r.asset == "images"}
    assert img["display_pilot"] == "allow" and img["publish_image"] == "conditional"


def test_alto_404_falls_back_to_text_without_geometry(env):
    opener, _ = server(alto_status=404)
    rep, out, _ = run_build(env, opener)
    assert rep["alto_404"] == 3 and any("repli texteBrut" in n for n in rep["notes"])
    spans = export.read_jsonl(out / "spans.jsonl", Span)
    assert spans and all(s.page_refs[0].bbox is None for s in spans)
    assert all(s.page_refs[0].alignment == "estimated" for s in spans)
    assert rep["notices"] >= 5 and rep["figures"] == 0


def test_stop_on_403_keeps_partial_slice(env):
    opener, calls = server(status403=True)
    rep, _out, _client = run_build(env, opener)
    assert any(n.startswith("ARRÊT") for n in rep["notes"]) and rep["spans"] == 0
    assert (env[0] / "raw" / "_stop.json").exists()
    assert sum("alto.xml" in u for u in calls) == 2  # deux 403 puis arrêt


def test_resolver_not_forced_on_dims_and_artist_only(env):
    opener, _ = server()
    ref = ReferenceArtwork(
        ref_id="louvre:1",
        source="louvre",
        external_id="1",
        artist="DUPONT Jean",
        dimensions_cm=(50.0, 65.0),
    )
    _, out, _ = run_build(env, opener, ref_index=[ref])
    a1 = next(
        a
        for a in export.read_jsonl(out / "artworks.jsonl", cat.Artwork)
        if a.catalogue_number == "1"
    )
    assert a1.resolution.status == "unresolved" and not a1.external_ids
    assert a1.resolution.candidates == ["louvre:1"] and "indépendants" in a1.resolution.reason


def test_local_dimensions_and_segmentation_noise():
    assert cat.local_dimensions_cm("H. 0, 96. - L. 0, 76. — B.") == (96.0, 76.0)
    assert cat.local_dimensions_cm("sans mesures") is None
    c = [(0, 0, 0, 1), (0, 0, 1, 2), (0, 0, 2, 900), (0, 0, 3, 3), (1, 0, 0, 4)]
    assert [x[3] for x in cat.accepted_starts(c, 5, 5)] == [1, 2, 3, 4]
    late = [(0, 0, 0, 40), (0, 0, 1, 41)]  # première série trop haute et incohérente
    assert cat.accepted_starts(late, 5, 5) == []


def test_review_adapter_on_gallica_slice(env):
    opener, _ = server()
    _, out, _ = run_build(env, opener)
    items = review.gallica_items(out)
    spans = {s.id: s for s in export.read_jsonl(out / "spans.jsonl", Span)}
    assert len(items) == len(export.read_jsonl(out / "links.jsonl", Link))
    for it in items:
        assert it.passage.text == spans[it.passage.span_id].text
        assert it.source.url.startswith("https://gallica.bnf.fr/ark:/12148/")
        assert it.source.page_image_url.endswith(".medres")
        for h in it.highlights:
            assert it.passage.text[h.start : h.end].strip()[0].isdigit()
    first = next(i for i in items if i.artwork.catalogue_number == "1")
    assert first.highlights and first.proposal.evidence_mechanism == "notice_structure"
    with3 = next(i for i in items if i.artwork.catalogue_number == "3")
    assert with3.artwork.image_url and with3.artwork.image_display_allowed
    q = review.make_combined_queue([("gallica-notices", out)], 0.15, 7)
    assert len(q) == len(items) and any(i.blind for i in q)


def test_toc_article_pages():
    toc = (
        b"<TEI><row><cell><seg>Paul Durrieu</seg></cell><cell><seg>QUELQUES PORTRAITS X</seg>"
        b"</cell>"
        b"<cell><xref>461</xref></cell></row><row><cell><seg>Autre</seg></cell><cell><seg>T</seg></cell>"
        b"<cell><xref>464</xref></cell></row></TEI>"
    )
    labels = [("", 1), ("461", 10), ("462", 11), ("463", 12), ("464", 13)]
    art = {"author": "Paul Durrieu", "title_match": "QUELQUES PORTRAITS"}
    assert cat.toc_article_pages(toc, art, labels) == [10, 11, 12]


def test_config_rejects_unknown_route(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump({**CFG, "route": "pdf"}))
    with pytest.raises(ValueError):
        cat.load_config(p)


def test_all_repo_configs_load():
    for p in sorted(Path("config/catalogues").glob("*.yaml")):
        if yaml.safe_load(p.read_text("utf-8")).get("source") != "gallica":
            continue  # autres voies (Quire) : gérées ailleurs
        cfg = cat.load_config(p)
        assert cfg.id == p.stem and cfg.ark


def test_match_text_index_prefers_exact_and_nearest():
    pages = [
        "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi",
        "Tout autre texte sans rapport avec la page precedente du tout du tout",
        "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi",
    ]
    assert cat.match_text_index(pages[0], pages, center=3) == 3  # à égalité, la plus proche
    assert cat.match_text_index("rien de commun ici", pages, center=2) is None


def test_estimate_offsets_uses_folio_anchors():
    labels = [("", 1), ("", 2), ("1", 3), ("2", 4), ("3", 5), ("4", 6)]
    pages = ["1 Titre courant\ntexte", "2 Titre courant\ntexte", "3 Titre courant\nx", "4 T\ny"]
    assert cat.estimate_offsets(pages, labels) == [2, 2, 2, 2]
    assert cat.estimate_offsets(["sans folio"], labels) == [0]


def test_alto_http_error_skips_page_without_crash(env):
    base, _ = server()

    def opener(url, headers):
        if "/f4/alto.xml" in url:
            return 500, {}, b"boom"
        return base(url, headers)

    rep, _out, _ = run_build(env, opener)
    assert rep["alto_errors"] == 1 and any("vue 4" in n for n in rep["notes"])
    assert rep["pages_alto"] == 5 and rep["notices"] >= 4


# --- correctifs de la voie Gallica : fixtures synthétiques avec les règles des configs du dépôt ---


def repo_seg(prefix):
    path = next(Path("config/catalogues").glob(f"{prefix}*.yaml"))
    return cat.load_config(path).segmentation


def pages_of(*pages):
    """Une page = liste de blocs ; la 1re ligne est en haut de page (y = 0,05)."""
    return [parse_alto(alto_xml(blocks)) for blocks in pages]


def texts(pages, notice):
    return [ln.text for pi, bi, a, b in notice.runs for ln in pages[pi].blocks[bi].lines[a : b + 1]]


def test_running_head_is_neither_heading_nor_passage_and_keeps_notice_open():
    seg = repo_seg("villot-1875")
    pages = pages_of(
        [["DURAND (Paul), né à Lyon.", "1. Le repos.", "Début de la description."]],
        [["DURAND. 9", "suite de la description."]],  # 1re ligne d'un bloc plus grand
    )
    (n,) = cat.segment(pages, seg)
    assert n.artist_heading == "DURAND (Paul), né à Lyon." and n.artist_name == "DURAND (Paul)"
    assert texts(pages, n) == [
        "1. Le repos.",
        "Début de la description.",
        "suite de la description.",
    ]
    assert "artist_heading_conflict" not in n.flags


def test_heading_closes_notice_and_biography_belongs_to_nothing():
    seg = repo_seg("villot-1875")
    pages = pages_of(
        [
            [
                "MARTIN (Luc), peintre.",
                "1. Une Vierge.",
                "H. 0, 57.— L. 0, 40.",
                "ANDREAS. MEDIOLANENSIS. FA. 1503.",
                "BERNARD (Jean), né à Parme,",
                "PARMA, peintre et graveur, mort jeune.",
                "Biographie de Bernard.",
                "2. Un portrait.",
                "ALEXANDRE VÉRONÈSE. — Voir TURCHI.",
                "texte hors notice",
                "3. Un paysage.",
            ]
        ]
    )
    n1, n2, n3 = cat.segment(pages, seg)
    assert texts(pages, n1)[-1] == "ANDREAS. MEDIOLANENSIS. FA. 1503."
    assert texts(pages, n2) == ["2. Un portrait."] and texts(pages, n3) == ["3. Un paysage."]
    assert n2.artist_heading == n3.artist_heading == "BERNARD (Jean), né à Parme,"


def test_running_head_conflict_flags_without_replacing_artist():
    seg = repo_seg("villot-1875")
    pages = pages_of(
        [["DURAND (Paul), né à Lyon.", "1. Un."]],
        [["ZANETTI. 3", "2. Deux."]],
    )
    n1, n2 = cat.segment(pages, seg)
    assert n1.flags == [] and n2.flags == ["artist_heading_conflict"]
    assert n2.artist_heading == "DURAND (Paul), né à Lyon."


def test_berthomieu_damaged_headings_are_kept_as_read():
    rx = repo_seg("berthomieu").artist_heading
    for line in [
        "\\TIEN (Joseph-Marie, comte), peintre.",
        "^ENGELIN (Alphonse). Lyon.",
        '"ATTIER (Jean-Marc). Paris.',
        "IUGAUD (attribué à).",
        "OGER, (Louis). Paris.",
        "HAUSSÂT (Henri).",
        "CAUNiS (Antoine de), peintre.",
        "BOUCHER (ou son École).",
        "PATEL (attribué à).",
        "INCONNUS",
        "XVIIe siècle.",
        "XVIIe siècle (Début du).",
        "XVIIIe siècle. — École de Poussin.",
        "XVII e siècle.",
        "VIII e siècle.",
        "siècle.",
    ]:
        assert rx.match(line), line
    for line in ["Élève de Gros (Paris).", "siècle, une famille qui", "H. 0, 57 (environ)."]:
        assert not rx.match(line), line


def test_unreliable_headings_close_notices_without_artist():
    seg = repo_seg("villot-1849")
    pages = pages_of([["1. Un.", "CORREGE (ÉCOLE DE).", "biographie", "2. La Joconde."]])
    n1, n2 = cat.segment(pages, seg)
    assert texts(pages, n1) == ["1. Un."] and n2.artist_heading is None
    assert n2.flags == ["artist_not_established"]


def test_bis_notices_and_report_counts(env, monkeypatch):
    seg = repo_seg("villot-1875")
    pages = pages_of(
        [["1. Un.", "1 bis. La Circoncision.", "1 bis. répété", "2 bis Deux.", "3. Fin."]]
    )
    assert [n.catalogue_number for n in cat.segment(pages, seg)] == ["1", "1 bis", "2 bis", "3"]
    _, cfgp = env
    cfg = {**CFG, "segmentation": {**CFG["segmentation"]}}
    cfg["segmentation"]["notice_start"] = (
        r"^\s*(?P<number>\d{1,4})(?:\s*(?P<suffix>bis|ter)\b\s*\.?|\s*\.)\s+(?=\S)"
    )
    cfg["segmentation"]["cross_reference"] = r"^\s*\d+\s*\.\s+Voir\s+le\s+n"
    cfgp.write_text(yaml.safe_dump(cfg))
    monkeypatch.setitem(PAGES, 3, [["2. Tableau.", "2 bis. Autre tableau."]])
    monkeypatch.setitem(PAGES, 4, [["3. Voir le n° 2 bis."]])
    rep, out, _ = run_build(env, server()[0])
    arts = {a.catalogue_number: a for a in export.read_jsonl(out / "artworks.jsonl", cat.Artwork)}
    assert arts["2 bis"].artwork_local_id == "fake-vol#2bis" and "3" not in arts
    assert rep["suffixed_notices"] == 1 and rep["cross_reference_notices"] == 1
    assert rep["notices_without_artist"] == 0 and rep["artist_heading_conflicts"] == 0
    spans = export.read_jsonl(out / "spans.jsonl", Span)
    flagged = [s for s in spans if s.content_flag == "no_analysis"]
    assert rep["no_analysis_spans"] == len(flagged) > 0
    linked = {lk.span_id for lk in export.read_jsonl(out / "links.jsonl", Link)}
    assert any(s.id in linked for s in flagged)


def indented_page(lines):
    """ALTO d'une page à partir de (x, texte) : le bord gauche est à x = 100."""
    xml = alto_xml([[t for _, t in lines]]).decode()
    out = xml.split("<TextLine ")
    for i, (x, _) in enumerate(lines, 1):
        out[i] = out[i].replace('HPOS="100"', f'HPOS="{x}"', 1)
    return parse_alto("<TextLine ".join(out).encode())


def test_margin_headings_readable_and_unreadable():
    seg = repo_seg("berthomieu")
    page = indented_page(
        [
            (100, "DURAND (Paul). Paris, 1800."),
            (100, "1 — Un."),
            (100, "GUILLAUME-ROGER. Paris, 4 février 1866. Élève de Gros."),
            (100, "2 — Deux."),
            (500, "PAUL TOURNAL. Né en 1805."),  # centré : inscription, reste dans la notice
            (100, "CLÉMENT DE RIS. Les Musées de province."),  # référence, pas un intitulé
            (100, "tAla (Clément), peintre amateur, en 1844."),
            (100, "3 — Trois."),
        ]
    )
    n1, n2, n3 = cat.segment([page], seg)
    assert texts([page], n1) == ["1 — Un."] and n2.artist_heading.startswith("GUILLAUME-ROGER.")
    assert len(texts([page], n2)) == 3
    assert n3.artist_heading is None and n3.flags == ["artist_not_established"]


def test_signature_is_only_a_flag():
    seg = repo_seg("berthomieu")
    head = "DURAND (Paul). Paris, 1800."
    assert cat.signature_conflicts("Signé à droite : Ernest\nMichel, 1875.", seg, head)
    assert not cat.signature_conflicts("Signé à droite : Du--\nrand, 1875.", seg, head)
    assert not cat.signature_conflicts("Signé à droite : M'. 68. Don de M. Barthe.", seg, head)
    assert not cat.signature_conflicts("Signé : Michel.", seg, "DURAND (d'après).")


def test_mixed_case_heading_and_head_matching_no_artist():
    seg = repo_seg("villot-1875")
    assert seg.artist_heading.match("Foscm (FERDINANDO).")
    assert seg.artist_heading.match("Foscm (FERDINANDO), né à Bologne.")
    assert not seg.artist_heading.match("Portrait (PAR) lui-même.")
    pages = pages_of(
        [["DURAND (Paul), né à Lyon.", "1. Un."]],
        [["ZANETTI. 3", "suite.", "BERNARD (Jean), né à Parme,", "2. Deux."]],
    )
    n1, n2 = cat.segment(pages, seg)
    assert n1.flags == n2.flags == ["artist_heading_conflict"]


# --- numérotation désordonnée (classement par artiste) ------------------------------------------


def test_unordered_numbering_starts_noise_merge_and_repeats():
    seg = repo_seg("lille-1902")
    assert seg.numbering == "unordered"
    pages = pages_of(
        [
            [
                "DURAND (Paul), Lille, 1830.",
                "1857. Méd. 2e cl. 1861.",
                "1. Achat à l'Exposition de Lille, 1866.",
                "81. Un lac.",
                "H. 1,73. — L. 2,50.",
                "1103. Un port.",
                "Il. 0,52. - L. 0,64.",
                "112. Sans voisin ni dimensions.",
                "90. Un bois.",
                "II. 1,10.",
                "91. Esquisse pour le même tableau.",
                "CAROLUS-DURAN, Lille, 4 juillet 1837.",
                "Biographie.",
                "113. Une cour.",
                "H. 0,33.",
                "13 4. Une ferme.",
                "H. 0,31.",
                "81. Un autre lac.",
                "H. 0,20.",
            ]
        ]
    )
    ns = cat.segment(pages, seg)
    assert [n.catalogue_number for n in ns] == ["81", "1103", "90", "91", "113", "81"]
    flagged = [n.catalogue_number for n in ns if "segmentation_uncertain" in n.flags]
    assert flagged == ["81", "113", "81"]  # numéro répété et fusion de deux notices
    assert [n.occurrence for n in ns if n.number == 81] == [1, 2]
    assert ns[4].artist_heading.startswith("CAROLUS-DURAN")
    assert not any("Biographie" in t for n in ns for t in texts(pages, n))


def test_unordered_build_keeps_repeated_numbers(env, monkeypatch):
    _, cfgp = env
    cfg = {**CFG, "segmentation": {**CFG["segmentation"], "numbering": "unordered"}}
    cfg["segmentation"]["dimension_line"] = r"^H\."
    cfgp.write_text(yaml.safe_dump(cfg))
    for v in range(2, 8):
        monkeypatch.setitem(PAGES, v, [[f"{900 - 7 * v}. Paysage avec une rivière.", "H. 1,00."]])
    monkeypatch.setitem(PAGES, 7, [["886. Autre grand paysage avec une rivière.", "H. 2,00."]])
    rep, out, _ = run_build(env, server()[0])
    arts = export.read_jsonl(out / "artworks.jsonl", cat.Artwork)
    assert rep["notices"] == 6 and rep["useful_pages"] == 6 and rep["missing_numbers"] == 0
    assert [a.artwork_local_id for a in arts if a.catalogue_number == "886"] == [
        "fake-vol#886",
        "fake-vol#886~2",
    ]
    assert {lk.status for lk in export.read_jsonl(out / "links.jsonl", Link)} == {
        "machine_proposed",
        "unresolved",
    }


@pytest.mark.parametrize("status", [404, 403])
def test_missing_manifest_is_optional_but_refusal_blocks(env, status):
    base, _ = server()

    def opener(url, headers):
        return (status, {}, b"") if "manifest.json" in url else base(url, headers)

    if status == 404:
        assert run_build(env, opener)[0]["notices"] == 6
    else:
        with pytest.raises(g.GallicaStop):
            run_build(env, opener)
