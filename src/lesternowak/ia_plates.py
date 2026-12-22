"""Voie `ia_djvu_plates` : une planche (reproduction) et une notice courte en regard.

Chaque notice porte en tête « PLATE N » ; chaque planche porte le même « PLATE N » imprimé dans un
coin. Le lien image -> notice passe par ce **numéro lu des deux côtés** (`plate_number`), jamais par
la position seule. Deux vetos ne font que s'abstenir : planche trop loin de sa notice (chiffre mal
lu par l'OCR) et titre lisible sous l'image qui contredit le titre de la notice. Les planches en
travers ne sont ni redressées ni devinées. Tout ce qui dépend du volume vient de
`config/catalogues/<id>.yaml`. Aucun texte n'est produit : les passages sont des extraits exacts
de l'OCR.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path

import yaml

from lesternowak import export
from lesternowak import ia_numbered as nb
from lesternowak import image_pairs as ip
from lesternowak import passage_triage as triage
from lesternowak.alto import AltoPage, Block, Line, union
from lesternowak.ia_djvu import IA_BASE, IAClient, _sha, _sheet, parse_djvu, text_rights
from lesternowak.models import (
    ArtworkRef,
    Decision,
    Evidence,
    ImagePair,
    Link,
    LinkStatus,
    PageFigure,
    PageRef,
    PassageFunction,
    Resolution,
    RightsDecision,
    Run,
    SourceAsset,
    Span,
)
from lesternowak.page_images import detect_regions

ROUTE = "ia_djvu_plates"
FRONTISPIECE = "frontispiece"
TITLE_UPPER = 0.8  # part de majuscules d'une ligne de titre
TITLE_MIN_LETTERS = 8  # en deçà, la légende ne permet pas de contredire la notice
TITLE_MIN_RATIO = 0.5
BODY_MIN_LINES = 2  # premier paragraphe de description
SHORT_BLOCK_LINES = 3  # un bloc court qui nomme musée ou école est une fiche, pas un paragraphe


@dataclass
class PlateConfig:
    id: str
    identifier: str
    type: str
    language: str
    rights_sheet: str
    rights_id: str
    first_page: int
    last_page: int
    catalogue: str
    running_header: re.Pattern
    notice_header: re.Pattern  # groupes « nums » (un ou plusieurs numéros) ou « front »
    unread_header: re.Pattern  # « PLATE » suivi d'un numéro illisible
    plate_number: re.Pattern  # coin de la planche, groupe « num »
    see_also: re.Pattern
    identification_line: re.Pattern  # musée, école, découverte
    extra_plate_pages: list[int] = field(default_factory=list)  # hors intervalle (frontispice)
    plate_max_line_chars: int = 44
    max_plate_distance: int = 2
    min_image_width: float = 0.08
    min_chars: int = 6
    min_letter_share: float = 0.55
    min_plausible_share: float = 0.55
    max_symbol_share: float = 0.04
    raw: dict = field(default_factory=dict)


def load_plate_config(path: Path) -> PlateConfig:
    d = yaml.safe_load(path.read_text("utf-8"))
    if d.get("source") != "internet_archive" or d.get("route") != ROUTE:
        raise ValueError(f"{path} : seule la voie {ROUTE} est gérée ici")
    sg = d["segmentation"]
    patterns = (
        "running_header",
        "notice_header",
        "unread_header",
        "plate_number",
        "see_also",
        "identification_line",
    )
    numbers = (
        "extra_plate_pages",
        "plate_max_line_chars",
        "max_plate_distance",
        "min_image_width",
        "min_chars",
        "min_letter_share",
        "min_plausible_share",
        "max_symbol_share",
    )
    return PlateConfig(
        id=d["id"],
        identifier=d["identifier"],
        type=d["type"],
        language=d.get("language", ""),
        rights_sheet=d["rights_sheet"],
        rights_id=d.get("rights_id", d["id"]),
        first_page=int(d["pages"]["first"]),
        last_page=int(d["pages"]["last"]),
        catalogue=d["entries"]["catalogue"],
        raw=d,
        **{k: re.compile(sg[k]) for k in patterns},
        **{k: sg[k] for k in numbers if k in sg},
    )


# --- segmentation ------------------------------------------------------------------------------


@dataclass
class Notice:
    ordinal: int
    page: int  # indice 0
    numbers: list[str]  # vide : numéro illisible
    header: tuple[int, int]  # offsets de page de l'en-tête
    title_lines: list[Line] = field(default_factory=list)
    body: list[tuple[str, Block]] = field(default_factory=list)  # section, bloc

    @property
    def title(self) -> str:
        return " ".join(ln.text for ln in self.title_lines)

    @property
    def label(self) -> str:
        return ", ".join(self.numbers)


def is_notice_page(cfg: PlateConfig, page: AltoPage) -> bool:
    long = sum(len(ln.text) > cfg.plate_max_line_chars for b in page.blocks for ln in b.lines)
    return long >= 2


def upper_share(s: str) -> float:
    letters = [c for c in s if c.isalpha()]
    return sum(c.isupper() for c in letters) / len(letters) if letters else 0.0


def _is_title(s: str) -> bool:
    return sum(c.isalpha() for c in s) >= 3 and upper_share(s) >= TITLE_UPPER


def _part(blk: Block, lines: list[Line]) -> Block:
    sub = Block(blk.id, union([x.bbox for x in lines]), lines)
    sub.start, sub.end = lines[0].start, lines[-1].end
    return sub


def _noise(cfg: PlateConfig, ln: Line) -> bool:
    """Titre courant, folio ou tache : hors notice."""
    head = ln.bbox[1] < 0.12 and cfg.running_header.search(ln.text)
    folio = ln.bbox[1] > 0.8 and len(ln.text) <= 6
    return bool(head or folio) or not any(c.isalnum() for c in ln.text) or len(ln.text) == 1


def parse_notice(cfg: PlateConfig, page: AltoPage, pi: int, ordinal: int) -> Notice | None:
    blocks = []
    for blk in sorted(page.blocks, key=lambda b: b.lines[0].bbox[1]):
        if lines := [ln for ln in blk.lines if not _noise(cfg, ln)]:
            blocks.append((blk, lines))
    notice: Notice | None = None
    described = False
    for blk, lines in blocks:
        rest: list[Line] = []
        for ln in lines:
            if notice is None:
                m = cfg.notice_header.fullmatch(ln.text.strip())
                if m:
                    nums = (
                        [FRONTISPIECE] if m["front"] else [n.strip() for n in m["nums"].split(",")]
                    )
                    notice = Notice(ordinal, pi, nums, (ln.start, ln.end))
                elif cfg.unread_header.fullmatch(ln.text.strip()):
                    notice = Notice(ordinal, pi, [], (ln.start, ln.end))
            elif not described and not rest and not notice.body and _is_title(ln.text):
                notice.title_lines.append(ln)
            else:
                rest.append(ln)
        if notice is None or not rest:
            continue
        see = [ln for ln in rest if cfg.see_also.search(ln.text.strip())]
        rest = [ln for ln in rest if ln not in see]
        if rest:
            first = rest[0].text.strip()
            described = described or (
                len(rest) >= BODY_MIN_LINES
                and len(first) > cfg.plate_max_line_chars
                and not first.startswith("[")
                and not (
                    len(rest) <= SHORT_BLOCK_LINES
                    and any(cfg.identification_line.search(ln.text) for ln in rest)
                )
            )
            section = "description" if described else "identification"
            notice.body.append((section, _part(blk, rest)))
        notice.body.extend(("see_also", _part(blk, [ln])) for ln in see)
    return notice


def segment_plates(pages: list[AltoPage], cfg: PlateConfig) -> tuple[list[Notice], list[int]]:
    """Notices et vues de texte sans en-tête reconnu (jamais rattachées)."""
    notices: list[Notice] = []
    orphans: list[int] = []
    for pi in range(cfg.first_page - 1, min(cfg.last_page, len(pages))):
        if not is_notice_page(cfg, pages[pi]):
            continue
        notice = parse_notice(cfg, pages[pi], pi, len(notices) + 1)
        if notice:
            notices.append(notice)
        else:
            orphans.append(pi + 1)
    return notices, orphans


def duplicated_numbers(notices: list[Notice]) -> set[str]:
    return {n for n, c in Counter(x for nt in notices for x in nt.numbers).items() if c > 1}


def notice_id(cfg: PlateConfig, notice: Notice) -> tuple[str, str]:
    key = "-".join(notice.numbers) or f"?{notice.ordinal}"
    local = f"{cfg.id}#{key}"
    return "loc_" + _sha(local)[:12], local


# --- tranche -----------------------------------------------------------------------------------


def build_plate_volume(
    cfg: PlateConfig, client: IAClient, out: Path, root: Path = Path(".")
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    meta_f = client.metadata(cfg.identifier)
    djvu = client.djvu(cfg.identifier)
    ia_meta = json.loads(meta_f.body).get("metadata", {})
    pages = parse_djvu(djvu.body)
    notices, orphans = segment_plates(pages, cfg)
    rights_text = text_rights(cfg, _sheet(cfg, root), ia_meta, t0)  # type: ignore[arg-type]
    run = Run(
        id="run_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "source": "internet_archive",
            "route": ROUTE,
            "identifier": cfg.identifier,
            "djvu_sha256": djvu.sha256,
            "rule": "E1 plate_notice_structure",
            "text_fidelity": "ocr_raw",
        },
        started_at=t0,
    )
    assets = {
        n.page: SourceAsset(
            id="ia_" + _sha(f"{cfg.identifier}|{n.page + 1}|{pages[n.page].text}")[:12],
            url=f"{IA_BASE}/details/{cfg.identifier}/page/n{n.page}/mode/1up",
            sha256=_sha(pages[n.page].text),
            captured_at=datetime.fromisoformat(djvu.captured_at),
            media_type="text/plain; charset=utf-8; source=djvu.xml (texte canonique de la page)",
            local_path=str(djvu.path),
        )
        for n in notices
    }
    duplicates = duplicated_numbers(notices)
    spans: dict[str, Span] = {}
    artworks: list[ArtworkRef] = []
    links: list[Link] = []
    rights = rights_text + nb.aic_image_rights(None, t0, "droits portés par les paires d'image")
    for notice in notices:
        a_id, local_id = notice_id(cfg, notice)
        txt = pages[notice.page].text
        asset = assets[notice.page]

        def attr(kind: str, a: int, b: int, value, *, src=txt, asset_id=asset.id) -> dict:
            return {
                "kind": kind,
                "asset_id": asset_id,
                "char_start": a,
                "char_end": b,
                "text": src[a:b],
                "value": value,
            }

        number_value = {"catalogue": cfg.catalogue, "number": notice.numbers}
        attrs = [
            attr(
                "catalogue_number" if notice.numbers else "catalogue_number_unreliable",
                *notice.header,
                number_value,
            )
        ]
        attrs += [attr("title", ln.start, ln.end, ln.text) for ln in notice.title_lines]
        heading = txt[slice(*notice.header)] + (f" — {notice.title}" if notice.title else "")
        doubt = not notice.numbers or bool(duplicates & set(notice.numbers))
        flags = (
            (["number_unknown"] if not notice.numbers else [])
            + (["number_duplicated"] if duplicates & set(notice.numbers) else [])
            + ([] if notice.title_lines else ["title_missing"])
        )
        artworks.append(
            ArtworkRef(
                id=a_id,
                catalogue_number=notice.label,
                artwork_local_id=local_id,
                local_label=heading,
                title=notice.title,
                local_attributes=attrs,
                flags=flags,
                resolution=Resolution(
                    status="unresolved", reason="[sans référentiel] aucun référentiel chargé"
                ),
            )
        )
        for para, (section, blk) in enumerate(notice.body):
            text = txt[blk.start : blk.end]
            if len(text.strip()) < cfg.min_chars:
                continue
            flag = nb.text_quality(cfg, text)  # type: ignore[arg-type]
            sid = "spn_" + _sha(f"{asset.id}|{blk.start}|{blk.end}|{text}")[:12]
            spans[sid] = Span(
                id=sid,
                asset_id=asset.id,
                section_label=f"plate {notice.label or '?'} · {section}",
                paragraph_index=para,
                char_start=blk.start,
                char_end=blk.end,
                text=text,
                text_fidelity="ocr_raw",
                quality_flag=flag,
                page_refs=[
                    PageRef(
                        view=notice.page + 1,
                        bbox=blk.bbox,
                        source_bbox=union([ln.src_bbox for ln in blk.lines]),
                        source_coordinate_system=(
                            f"djvu_xml:pixel:{pages[notice.page].width:g}"
                            f"x{pages[notice.page].height:g}"
                        ),
                    )
                ],
            )
            # renvois et fiche courte : surtout des nombres et des abréviations, liés quand même
            if flag and section == "description":
                continue
            links.append(
                Link(
                    id="lnk_" + _sha(f"{a_id}|{sid}|notice_structure")[:12],
                    artwork_id=a_id,
                    span_id=sid,
                    role=PassageFunction.unclassified,
                    evidence=[
                        Evidence(
                            mechanism="notice_structure",
                            quoted_heading=heading,
                            explanation=f"E1 : passage ({section}) de la notice de planche, "
                            "rattaché par la structure ; non validé."
                            + (" Numéro illisible ou en double." if doubt else ""),
                        )
                    ],
                    status=LinkStatus.unresolved if doubt else LinkStatus.machine_proposed,
                    rights=rights,
                    run_id=run.id,
                )
            )
    out.mkdir(parents=True, exist_ok=True)
    export.write_jsonl(out / "artworks.jsonl", artworks)
    export.write_jsonl(out / "spans.jsonl", list(spans.values()))
    export.write_jsonl(out / "links.jsonl", links)
    export.write_jsonl(out / "assets.jsonl", list(assets.values()))
    export.write_jsonl(out / "runs.jsonl", [run])
    export.write_jsonl(out / "rights.jsonl", rights_text)
    numbers = [int(x) for n in notices for x in n.numbers if x.isdigit()]
    report = {
        "catalogue": cfg.id,
        "identifier": cfg.identifier,
        "notices": len(notices),
        "numbers_read": len(numbers),
        "missing_numbers": sorted(set(range(1, max(numbers, default=0) + 1)) - set(numbers)),
        "duplicate_numbers": sorted(duplicates),
        "unread_headers": [n.page + 1 for n in notices if not n.numbers],
        "without_title": [n.label for n in notices if not n.title_lines],
        "without_description": [
            n.label for n in notices if not any(s == "description" for s, _ in n.body)
        ],
        "text_pages_without_header": orphans,
        "spans": len(spans),
        "spans_by_section": dict(Counter(s.section_label.split(" · ")[1] for s in spans.values())),
        "links": len(links),
        "links_proposed": sum(lk.status == LinkStatus.machine_proposed for lk in links),
        "links_unresolved": sum(lk.status == LinkStatus.unresolved for lk in links),
        "djvu_sha256": djvu.sha256,
        "client_requests": client.requests,
    }
    export.dump_json(out / "report.json", report)
    return report


# --- planches ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlatePage:
    view: int
    number: str | None  # numéro lu dans le coin ; None : illisible ou absent
    number_line: str  # ligne exacte de l'OCR
    title_lines: tuple[str, ...]  # légende sous l'image, lignes exactes


def read_plate_page(cfg: PlateConfig, lines: list[Line], view: int) -> PlatePage:
    hits = [(ln, m) for ln in lines if (m := cfg.plate_number.fullmatch(ln.text.strip()))]
    number, number_line = None, ""
    if len({m["num"] for _, m in hits}) == 1:
        number, number_line = str(int(hits[0][1]["num"])), hits[0][0].text
    titles = tuple(
        ln.text
        for ln in lines
        if ln.text != number_line and not ln.text.startswith(("[", "{")) and _is_title(ln.text)
    )
    return PlatePage(view, number, number_line, titles)


def _letters(s: str) -> str:
    return "".join(c for c in s.upper() if c.isalpha())


def titles_conflict(caption: tuple[str, ...], title: str) -> bool:
    """Vrai seulement si une légende lisible ne ressemble en rien au titre de la notice."""
    b = _letters(title)
    lines = [_letters(t) for t in caption]
    lines = [a for a in lines if len(a) >= TITLE_MIN_LETTERS]
    if not lines or len(b) < TITLE_MIN_LETTERS:
        return False
    return not any(
        a in b or b in a or SequenceMatcher(None, a, b).ratio() >= TITLE_MIN_RATIO
        for a in [*lines, "".join(lines)]
    )


def match_plate(
    cfg: PlateConfig,
    plate: PlatePage,
    times: Counter[str],
    by_number: dict[str, list[tuple[ArtworkRef, int]]],
) -> tuple[ArtworkRef | None, str]:
    """(notice, motif de non-résolution). `times` : nombre de vues portant chaque numéro."""
    n = plate.number
    if n is None:
        return None, "aucun numéro de planche lisible"
    found = by_number.get(n, [])
    if times[n] > 1:
        return None, f"numéro {n} lu sur plusieurs planches"
    if not found:
        return None, f"numéro {n} sans notice de même numéro"
    if len(found) > 1:
        return None, f"numéro {n} porté par plusieurs notices"
    art, view = found[0]
    if abs(plate.view - view) > cfg.max_plate_distance:
        return None, f"numéro {n} : notice à plus de {cfg.max_plate_distance} vues de la planche"
    if titles_conflict(plate.title_lines, art.title):
        return None, f"numéro {n} : titre de la légende différent de celui de la notice"
    return art, ""


def plate_image_rights(sheet: dict, number: str | None, at: datetime) -> list[RightsDecision]:
    """`allow` du volume, sauf planche écartée par la fiche ou de numéro illisible."""
    block = sheet.get("book_images") or {}
    restricted = {str(k): v for k, v in (block.get("restricted_plates") or {}).items()}
    why = (
        "numéro de planche non lu : crédit photographique non rattaché"
        if number is None
        else restricted.get(number)
    )
    decisions = ip.book_image_rights(sheet, at)
    if why:
        decisions = [
            d.model_copy(update={"decision": Decision.unknown, "basis": why}) for d in decisions
        ]
    return decisions


def build_plate_pairs(
    cfg: PlateConfig, client: IAClient, out: Path, root: Path = Path(".")
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    artworks = export.read_jsonl(out / "artworks.jsonl", ArtworkRef)
    links = export.read_jsonl(out / "links.jsonl", Link)
    if not links:
        raise FileNotFoundError(f"{out / 'links.jsonl'} absent ou vide : lancer d'abord ia-build")
    spans = {sp.id: sp for sp in export.read_jsonl(out / "spans.jsonl", Span)}
    spans_of: dict[str, list[str]] = {}
    for lk in links:
        if lk.status == LinkStatus.machine_proposed:
            spans_of.setdefault(lk.artwork_id, []).append(lk.span_id)
    rules = triage.load_rules(cfg.raw.get("passage_triage"))
    djvu = client.djvu(cfg.identifier)
    pages = parse_djvu(djvu.body)
    sheet = _sheet(cfg, root)  # type: ignore[arg-type]
    run = Run(
        id="run_pairs_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "djvu_sha256": djvu.sha256,
            "rule": "plate_number",
            "triage": "I2 passage_triage",
        },
        started_at=t0,
    )
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.glob("pair_*.jpg"):
        old.unlink()

    views = [
        v
        for v in range(cfg.first_page, min(cfg.last_page, len(pages)) + 1)
        if not is_notice_page(cfg, pages[v - 1])
    ]
    found: list[tuple[PlatePage, list]] = []
    empty_pages: list[int] = []
    rejected: Counter[str] = Counter()
    for view in sorted({*cfg.extra_plate_pages, *views}):
        lines = [ln for b in pages[view - 1].blocks for ln in b.lines]
        page, _ = ip.page_image(client, cfg.identifier, view)
        regions = detect_regions(page, [(ln.text, ln.bbox) for ln in lines])
        rejected.update(r.rejected for r in regions if r.rejected)
        kept = []
        for r in regions:
            if r.rejected:
                continue
            if r.bbox[2] - r.bbox[0] <= cfg.min_image_width:  # reliure, légende verticale
                rejected["narrow_strip"] += 1
                continue
            kept.append(r)
        if not kept:
            empty_pages.append(view)
            continue
        found.append((read_plate_page(cfg, lines, view), kept))

    times = Counter(p.number for p, _ in found if p.number)
    by_number: dict[str, list[tuple[ArtworkRef, int]]] = {}
    notice_view: dict[str, int] = {}
    for a in artworks:
        notice_view[a.id] = next(
            spans[lk.span_id].page_refs[0].view for lk in links if lk.artwork_id == a.id
        )
        if not {"number_unknown", "number_duplicated"} & set(a.flags):
            for n in a.catalogue_number.split(", "):
                by_number.setdefault(n, []).append((a, notice_view[a.id]))

    pairs: list[ImagePair] = []
    distances: list[int] = []
    for plate, regions in found:
        art, why = match_plate(cfg, plate, times, by_number)
        key = art.id if art else None
        if art and not spans_of.get(art.id):
            why, key = "notice sans passage lié", None
        status = LinkStatus.machine_proposed if key else LinkStatus.unresolved
        if key:
            distances.append(abs(plate.view - notice_view[key]))
            expl = f"numéro {plate.number} lu sur la planche et en tête de la notice"
        else:
            expl = why
        candidates = (
            [key]
            if key
            else [
                a.id
                for a in artworks
                if abs(notice_view[a.id] - plate.view) <= 1
                or (plate.view in cfg.extra_plate_pages and a.catalogue_number == FRONTISPIECE)
            ]
        )
        for r in regions:
            pid = (
                "pair_"
                + _sha(f"{cfg.identifier}|{plate.view}|{[round(v, 3) for v in r.bbox]}")[:12]
            )
            rel = f"images/{pid}.jpg"
            page, url = ip.page_image(client, cfg.identifier, plate.view)
            ip.crop(page, r.bbox).save(out / rel, quality=90)
            pairs.append(
                ImagePair(
                    id=pid,
                    artwork_id=key,
                    candidate_artwork_ids=candidates,
                    figure=PageFigure(
                        view=plate.view,
                        bbox=r.bbox,
                        score=r.score,
                        source_image_url=url,
                        viewer_url=f"{IA_BASE}/details/{cfg.identifier}/page/n{plate.view - 1}"
                        "/mode/1up",
                        local_path=rel,
                        caption=plate.title_lines[0] if plate.title_lines else "",
                    ),
                    span_ids=spans_of.get(key, []) if key else [],
                    evidence=Evidence(
                        mechanism="plate_number",
                        quoted_heading=plate.number_line,
                        explanation=expl + (f" ; {r.doubt}" if r.doubt else "") + " ; non vérifié.",
                    ),
                    status=LinkStatus.unresolved if r.doubt else status,
                    rights=plate_image_rights(sheet, plate.number, t0),
                    run_id=run.id,
                )
            )

    triaged = {i: triage.classify(spans[i], rules) for p in pairs for i in p.span_ids}
    for p in pairs:
        p.passages = [triaged[i] for i in p.span_ids]
    export.write_jsonl(out / "pairs.jsonl", pairs)
    export.write_jsonl(out / "pairs_runs.jsonl", [run])
    labels = {a.id: a.catalogue_number or "?" for a in artworks}
    sheet_path = ip.contact_sheet(out, pairs, labels)
    proposed = [p for p in pairs if p.status == LinkStatus.machine_proposed]
    with_image = {p.artwork_id for p in proposed}
    report = {
        "catalogue": cfg.id,
        "notices": len(artworks),
        "plate_pages": len(found),
        "pages_without_text_or_image": empty_pages,
        "images": len(pairs),
        "plate_numbers_read": sum(p.number is not None for p, _ in found),
        "pairs_proposed": len(proposed),
        "pairs_unresolved": len(pairs) - len(proposed),
        "pairs_proposed_image_tdm_unknown": sum(
            any(d.action == "tdm" and d.decision != Decision.allow for d in p.rights)
            for p in proposed
        ),
        "unresolved_reasons": [
            {"view": p.figure.view, "caption": p.figure.caption, "why": p.evidence.explanation}
            for p in pairs
            if p.status == LinkStatus.unresolved
        ],
        "max_view_distance_plate_notice": max(distances, default=0),
        "notices_without_image": [
            a.catalogue_number or "?" for a in artworks if a.id not in with_image
        ],
        "regions_rejected": dict(rejected),
        "passage_categories": dict(Counter(t.category for t in triaged.values())),
        "contact_sheet": str(sheet_path),
        "client_requests": client.requests,
    }
    export.dump_json(out / "pairs_report.json", report)
    return report
