"""Voie `ia_djvu_chapters` : une planche hors texte (titre imprimé) et un chapitre par œuvre.

Chaque chapitre s'ouvre par son titre en capitales ; chaque planche porte le titre de l'œuvre sous
l'image (ou verticalement, pour une planche en travers). Le lien image -> chapitre est **l'égalité
des deux titres** après normalisation (`plate_title`), jamais la position. Titre non lu, différent
ou porté par plusieurs chapitres ou planches : `unresolved`. Tout ce qui dépend du volume vient de
`config/catalogues/<id>.yaml`. Aucun texte n'est produit : les passages sont des extraits exacts de
l'OCR, un par paragraphe de la numérisation (un paragraphe à cheval sur deux pages en donne deux).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

import yaml
from PIL import Image
from rapidfuzz import fuzz

from lesternowak import export
from lesternowak import ia_numbered as nb
from lesternowak import image_pairs as ip
from lesternowak import passage_triage as triage
from lesternowak.alto import AltoPage, Block, Line, union
from lesternowak.ia_djvu import IA_BASE, IAClient, _sha, _sheet, parse_djvu, text_rights
from lesternowak.ia_plates import _is_title, _part
from lesternowak.models import (
    ArtworkRef,
    Evidence,
    ImagePair,
    Link,
    LinkStatus,
    PageFigure,
    PageRef,
    PassageFunction,
    Resolution,
    Run,
    SourceAsset,
    Span,
)
from lesternowak.page_images import detect_regions

ROUTE = "ia_djvu_chapters"
# numéro de chapitre seul sur sa ligne (l'OCR lit « III » « Ill », « VI » « YI »)
NUMERAL = re.compile(r"\W{0,2}[IVXYLl1]{1,7}\W{0,2}")
# numéro suivi d'un séparateur, en tête d'un titre : « XII. », « IV — », lu aussi « TV. », « vn. »
NUMERAL_PREFIX = re.compile(r"^\s*(?:[IVXLTYl1]{1,6}|[ivxlnm]{1,4})\s*[.\-—]\s*")
# avant le titre, une ligne d'au plus tant de caractères utiles est un numéro mal lu (« n », « vm »,
# « s* ») ou une poussière : elle n'empêche pas de lire le titre
PRELUDE_MAX = 4
# frontières d'un chapitre (abstention plutôt qu'un texte d'une autre œuvre)
OTHER_TITLE_SCORE = 85  # ligne en capitales proche du titre d'une autre œuvre : coupe
OTHER_TITLE_DOUBT = 92  # ligne isolée en bas de casse : chapitre douteux
OWN_TITLE_SCORE = 75  # en deçà, un titre n'est pas celui du chapitre
LONG_CHAPTER = 1.7  # fois la longueur médiane : un titre a pu être manqué
MARGIN_JUNK = (0.05, 0.95)  # une ligne entièrement hors de ces bornes est du bruit de reliure


@dataclass
class ChapterConfig:
    id: str
    identifier: str
    type: str
    language: str
    rights_sheet: str
    rights_id: str
    first_page: int
    last_page: int
    catalogue: str
    footnote: re.Pattern
    header_max_y: float = 0.1  # titre courant et folio au-dessus
    title_max_y: float = 0.35  # le titre d'un chapitre est au-dessus
    # planche : pas de titre courant et moins de `prose_min_lines` lignes de prose (le bruit d'OCR
    # sur une image ou un crédit imprimé n'en font pas)
    prose_min_lines: int = 4
    prose_min_chars: int = 30
    extra_plate_pages: list[int] = field(default_factory=list)  # hors intervalle (frontispice)
    min_image_width: float = 0.08
    min_chars: int = 6
    min_letter_share: float = 0.55
    min_plausible_share: float = 0.55
    max_symbol_share: float = 0.04
    raw: dict = field(default_factory=dict)


def load_chapter_config(path: Path) -> ChapterConfig:
    d = yaml.safe_load(path.read_text("utf-8"))
    if d.get("source") != "internet_archive" or d.get("route") != ROUTE:
        raise ValueError(f"{path} : seule la voie {ROUTE} est gérée ici")
    sg = d["segmentation"]
    numbers = (
        "header_max_y",
        "title_max_y",
        "prose_min_lines",
        "prose_min_chars",
        "extra_plate_pages",
        "min_image_width",
        "min_chars",
        "min_letter_share",
        "min_plausible_share",
        "max_symbol_share",
    )
    return ChapterConfig(
        id=d["id"],
        identifier=d["identifier"],
        type=d["type"],
        language=d.get("language", ""),
        rights_sheet=d["rights_sheet"],
        rights_id=d.get("rights_id", d["id"]),
        first_page=int(d["pages"]["first"]),
        last_page=int(d["pages"]["last"]),
        catalogue=d["entries"]["catalogue"],
        footnote=re.compile(sg["footnote"]),
        raw=d,
        **{k: sg[k] for k in numbers if k in sg},
    )


# --- segmentation ------------------------------------------------------------------------------


@dataclass
class Chapter:
    ordinal: int
    page: int  # indice 0 de la page d'ouverture
    title_lines: list[Line]
    body: list[tuple[int, str, Block]] = field(default_factory=list)  # page, section, bloc
    cut_start: bool = False  # ouvert par une coupe : œuvre incertaine, jamais rattaché
    doubt: str = ""  # frontières douteuses : liens et paires `unresolved`

    @property
    def title(self) -> str:
        return " ".join(ln.text for ln in self.title_lines)


def _lines(page: AltoPage) -> list[Line]:
    return [ln for b in page.blocks for ln in b.lines]


def _running_head(cfg: ChapterConfig, ln: Line) -> bool:
    return ln.bbox[1] < cfg.header_max_y and (
        _is_title(ln.text) or (len(ln.text) <= 6 and any(c.isalnum() for c in ln.text))
    )


def is_plate_page(cfg: ChapterConfig, page: AltoPage) -> bool:
    lines = _lines(page)
    prose = sum(
        len(ln.text) > cfg.prose_min_chars and nb.letter_share(ln.text) > 0.8 for ln in lines
    )
    return prose < cfg.prose_min_lines and not any(
        ln.bbox[1] < cfg.header_max_y and _is_title(ln.text) for ln in lines
    )


def _noise(cfg: ChapterConfig, ln: Line) -> bool:
    gutter = ln.bbox[2] < MARGIN_JUNK[0] or ln.bbox[0] > MARGIN_JUNK[1]
    return gutter or _running_head(cfg, ln) or not any(c.isalnum() for c in ln.text)


def chapter_heading(cfg: ChapterConfig, lines: list[Line]) -> list[Line]:
    """Lignes en capitales en tête de page, sous la zone du titre courant et avant tout texte."""
    title: list[Line] = []
    for ln in sorted(lines, key=lambda x: x.bbox[1]):
        text = ln.text.strip()
        in_zone = ln.bbox[1] < cfg.title_max_y
        if not title and (
            NUMERAL.fullmatch(text)
            or (in_zone and sum(map(str.isalnum, text)) <= PRELUDE_MAX and not _is_title(text))
        ):
            continue
        if not (in_zone and _is_title(NUMERAL_PREFIX.sub("", text))):
            break
        title.append(ln)
    return title


def _similar(key: str, others: set[str]) -> float:
    return max((fuzz.ratio(key, o) for o in others), default=0.0)


def _title_breach(
    cfg: ChapterConfig, ln: Line, alone: bool, own: set[str], titles: set[str]
) -> str | None:
    """« cut » : la ligne ouvre visiblement autre chose ; « doubt » : elle y ressemble."""
    key = normalize_title(ln.text)
    if len(key) < 6 or _similar(key, own) >= OWN_TITLE_SCORE:
        return None
    others = {t for t in titles if _similar(t, own) < OWN_TITLE_SCORE}
    score = _similar(key, others)
    text = NUMERAL_PREFIX.sub("", ln.text.strip())
    if _is_title(text) and nb.letter_share(text) > 0.7:
        if score >= OTHER_TITLE_SCORE or alone or ln.bbox[1] < cfg.title_max_y:
            return "cut"
    elif alone and score >= OTHER_TITLE_DOUBT:  # une mention dans la prose ne compte pas
        # en tête de page, c'est un titre que l'OCR a rendu en bas de casse
        return "cut" if ln.bbox[1] < cfg.title_max_y else "doubt"
    return None


def _guard_boundaries(
    cfg: ChapterConfig, chapters: list[Chapter], pages: list[AltoPage], plate_titles: set[str]
) -> list[Chapter]:
    """Coupe un chapitre à la première ligne qui ressemble à un autre titre (le reste n'est rattaché
    à aucune planche) et marque douteux les chapitres anormalement longs."""
    titles = plate_titles | {k for c in chapters for k in title_keys(c.title)}
    out: list[Chapter] = []
    for chapter in chapters:
        out.append(chapter)
        current, own = chapter, title_keys(chapter.title)
        body, chapter.body = chapter.body, []
        for pi, section, blk in body:
            start = 0
            for i, ln in enumerate(blk.lines if section == "body" else []):
                breach = _title_breach(cfg, ln, len(blk.lines) == 1, own, titles)
                if breach == "doubt":
                    current.doubt = current.doubt or (
                        f"vue {pi + 1} : « {ln.text} » ressemble au titre d'une autre œuvre"
                    )
                if breach != "cut":
                    continue
                if blk.lines[start:i]:
                    current.body.append((pi, section, _part(blk, blk.lines[start:i])))
                current = Chapter(0, pi, [ln], cut_start=True)
                out.append(current)
                own, start = title_keys(ln.text), i + 1
            if blk.lines[start:]:
                part = _part(blk, blk.lines[start:]) if start else blk
                current.body.append((pi, section, part))
    for n, c in enumerate(out, 1):
        c.ordinal = n
    sizes = [sum(len(ln.text) for _, _, b in c.body for ln in b.lines) for c in out]
    if len(out) >= 4:
        limit = LONG_CHAPTER * median(sizes)
        for c, size in zip(out, sizes, strict=True):
            if size > limit:
                c.doubt = c.doubt or (
                    "chapitre anormalement long : un titre de chapitre a pu ne pas être lu"
                )
    return out


def segment_chapters(
    pages: list[AltoPage], cfg: ChapterConfig
) -> tuple[list[Chapter], list[int], list[int]]:
    """Chapitres, vues de planche, et vues de texte avant le premier titre (jamais rattachées)."""
    chapters: list[Chapter] = []
    plates: list[int] = []
    orphans: list[int] = []
    for pi in range(cfg.first_page - 1, min(cfg.last_page, len(pages))):
        if is_plate_page(cfg, pages[pi]):
            plates.append(pi + 1)
            continue
        kept = [
            (blk, lines)
            for blk in sorted(pages[pi].blocks, key=lambda b: b.lines[0].bbox[1])
            if (lines := [ln for ln in blk.lines if not _noise(cfg, ln)])
        ]
        found = [ln for _, lines in kept for ln in lines]
        heading = chapter_heading(cfg, found)
        if heading:
            chapters.append(Chapter(len(chapters) + 1, pi, heading))
        if not chapters:
            orphans.append(pi + 1)
            continue
        # le titre et ce qui le précède (numéro mal lu) n'appartiennent pas au texte
        taken = {ln.start for ln in heading}
        if heading:
            taken |= {ln.start for ln in found if ln.bbox[1] < heading[0].bbox[1]}
        for blk, lines in kept:
            rest = [
                ln
                for ln in lines
                if ln.start not in taken and not (heading and NUMERAL.fullmatch(ln.text.strip()))
            ]
            cut = next(
                (
                    i
                    for i, ln in enumerate(rest)
                    if ln.bbox[1] > 0.8 and cfg.footnote.search(ln.text)
                ),
                len(rest),
            )
            for section, part in (("body", rest[:cut]), ("footnote", rest[cut:])):
                if part:
                    chapters[-1].body.append((pi, section, _part(blk, part)))
    plate_titles = {
        k
        for v in {*cfg.extra_plate_pages, *plates}
        if v <= len(pages)
        for ln in caption_lines(_lines(pages[v - 1]))
        for k in title_keys(ln.text)
    }
    return _guard_boundaries(cfg, chapters, pages, plate_titles), plates, orphans


def chapter_id(cfg: ChapterConfig, chapter: Chapter) -> tuple[str, str]:
    local = f"{cfg.id}#{chapter.ordinal}"
    return "loc_" + _sha(local)[:12], local


# --- tranche -----------------------------------------------------------------------------------


def build_chapter_volume(
    cfg: ChapterConfig, client: IAClient, out: Path, root: Path = Path(".")
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    meta_f = client.metadata(cfg.identifier)
    djvu = client.djvu(cfg.identifier)
    ia_meta = json.loads(meta_f.body).get("metadata", {})
    pages = parse_djvu(djvu.body)
    chapters, plates, orphans = segment_chapters(pages, cfg)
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
            "rule": "E1 chapter_structure",
            "text_fidelity": "ocr_raw",
        },
        started_at=t0,
    )
    assets: dict[int, SourceAsset] = {}

    def asset(pi: int) -> SourceAsset:
        if pi not in assets:
            assets[pi] = SourceAsset(
                id="ia_" + _sha(f"{cfg.identifier}|{pi + 1}|{pages[pi].text}")[:12],
                url=f"{IA_BASE}/details/{cfg.identifier}/page/n{pi}/mode/1up",
                sha256=_sha(pages[pi].text),
                captured_at=datetime.fromisoformat(djvu.captured_at),
                media_type="text/plain; charset=utf-8; source=djvu.xml (texte canonique)",
                local_path=str(djvu.path),
            )
        return assets[pi]

    spans: dict[str, Span] = {}
    artworks: list[ArtworkRef] = []
    links: list[Link] = []
    rights = rights_text + nb.aic_image_rights(None, t0, "droits portés par les paires d'image")
    for chapter in chapters:
        a_id, local_id = chapter_id(cfg, chapter)
        src = pages[chapter.page].text
        artworks.append(
            ArtworkRef(
                id=a_id,
                catalogue_number=str(chapter.ordinal),
                artwork_local_id=local_id,
                local_label=chapter.title,
                title=chapter.title,
                local_attributes=[
                    {
                        "kind": "title",
                        "asset_id": asset(chapter.page).id,
                        "char_start": ln.start,
                        "char_end": ln.end,
                        "text": src[ln.start : ln.end],
                        "value": ln.text,
                    }
                    for ln in chapter.title_lines
                ],
                flags=["number_is_chapter_order"]
                + (["boundary_uncertain"] if chapter.cut_start or chapter.doubt else []),
                resolution=Resolution(
                    status="unresolved", reason="[sans référentiel] aucun référentiel chargé"
                ),
            )
        )
        for para, (pi, section, blk) in enumerate(chapter.body):
            text = pages[pi].text[blk.start : blk.end]
            if len(text.strip()) < cfg.min_chars:
                continue
            flag = nb.text_quality(cfg, text)  # type: ignore[arg-type]
            aid = asset(pi).id
            sid = "spn_" + _sha(f"{aid}|{blk.start}|{blk.end}|{text}")[:12]
            spans[sid] = Span(
                id=sid,
                asset_id=aid,
                section_label=f"chapter {chapter.ordinal} · {section}",
                paragraph_index=para,
                char_start=blk.start,
                char_end=blk.end,
                text=text,
                text_fidelity="ocr_raw",
                quality_flag=flag,
                page_refs=[
                    PageRef(
                        view=pi + 1,
                        bbox=blk.bbox,
                        source_bbox=union([ln.src_bbox for ln in blk.lines]),
                        source_coordinate_system=(
                            f"djvu_xml:pixel:{pages[pi].width:g}x{pages[pi].height:g}"
                        ),
                    )
                ],
            )
            if flag or chapter.cut_start:
                continue
            links.append(
                Link(
                    id="lnk_" + _sha(f"{a_id}|{sid}|chapter_structure")[:12],
                    artwork_id=a_id,
                    span_id=sid,
                    role=PassageFunction.unclassified,
                    evidence=[
                        Evidence(
                            mechanism="chapter_structure",
                            quoted_heading=chapter.title,
                            explanation=f"E1 : paragraphe ({section}) du chapitre de l'œuvre, "
                            "rattaché par la structure ; non validé."
                            + (f" Non résolu, {chapter.doubt}." if chapter.doubt else ""),
                        )
                    ],
                    status=LinkStatus.unresolved if chapter.doubt else LinkStatus.machine_proposed,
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
    report = {
        "catalogue": cfg.id,
        "identifier": cfg.identifier,
        "chapters": [{"n": c.ordinal, "view": c.page + 1, "title": c.title} for c in chapters],
        "plate_pages": plates,
        "text_pages_before_first_chapter": orphans,
        "spans": len(spans),
        "boundaries_uncertain": [
            {"n": c.ordinal, "why": c.doubt or "ouvert par une coupe", "title": c.title}
            for c in chapters
            if c.cut_start or c.doubt
        ],
        "spans_by_section": dict(Counter(s.section_label.split(" · ")[1] for s in spans.values())),
        "spans_flagged_not_linked": sum(bool(s.quality_flag) for s in spans.values()),
        "links": len(links),
        "djvu_sha256": djvu.sha256,
        "client_requests": client.requests,
    }
    export.dump_json(out / "report.json", report)
    return report


# --- planches ----------------------------------------------------------------------------------


def normalize_title(text: str) -> str:
    """Capitales sans accents, lettres seules ; retire en tête le numéro romain, la lettre isolée
    (bruit de reliure, sauf « A ») et l'article « THE »."""
    plain = unicodedata.normalize("NFKD", NUMERAL_PREFIX.sub("", text).upper())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    words = re.sub(r"[^A-Z]+", " ", plain).split()
    if words and len(words[0]) == 1 and words[0] != "A":
        words = words[1:]
    return " ".join(words[1:] if words[:1] == ["THE"] else words)


def title_keys(title: str) -> set[str]:
    """Titre entier et, pour « X, or Y », chacun des deux titres."""
    return {k for t in [title, *re.split(r",\s*(?i:or)\s+", title)] if (k := normalize_title(t))}


def caption_lines(lines: list[Line]) -> list[Line]:
    return [
        ln
        for ln in lines
        if _is_title(ln.text) and nb.letter_share(ln.text) > 0.7 and normalize_title(ln.text)
    ]


def match_title(caption: list[Line], by_title: dict[str, list[str]]) -> tuple[str | None, str]:
    """(identifiant du chapitre, motif de non-résolution). Égalité stricte après normalisation :
    d'une ligne de la légende, ou de toutes ses lignes bout à bout."""
    if not caption:
        return None, "aucun titre lu sur la page de la planche"
    keys = [normalize_title(ln.text) for ln in caption]
    keys.append(normalize_title(" ".join(ln.text for ln in caption)))
    found = {a for k in keys for a in by_title.get(k, [])}
    if len(found) == 1:
        return found.pop(), ""
    if found:
        return None, "titre porté par plusieurs chapitres"
    return None, "titre de la planche différent de tous les titres de chapitre"


def quarter_turn(caption: list[Line], width: float, height: float) -> Image.Transpose | None:
    """Planche en travers : la légende est plus haute que large ; le sens de lecture de ses mots
    (de bas en haut ou de haut en bas) dit comment redresser la découpe."""
    for ln in caption:
        x0, y0, x1, y1 = ln.bbox
        if (y1 - y0) * height <= (x1 - x0) * width or len(ln.words) < 2:
            continue
        upwards = ln.words[0].bbox[1] > ln.words[-1].bbox[1]
        return Image.Transpose.ROTATE_270 if upwards else Image.Transpose.ROTATE_90
    return None


def build_chapter_pairs(
    cfg: ChapterConfig, client: IAClient, out: Path, root: Path = Path(".")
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
        spans_of.setdefault(lk.artwork_id, []).append(lk.span_id)
    rules = triage.load_rules(cfg.raw.get("passage_triage"))
    djvu = client.djvu(cfg.identifier)
    pages = parse_djvu(djvu.body)
    chapters, plate_views, _ = segment_chapters(pages, cfg)
    by_title: dict[str, list[str]] = {}
    starts: list[tuple[int, str]] = []
    doubts: dict[str, str] = {}
    for c in chapters:
        a_id, _ = chapter_id(cfg, c)
        if c.doubt:
            doubts[a_id] = c.doubt
        for k in set() if c.cut_start else title_keys(c.title):
            by_title.setdefault(k, []).append(a_id)
        starts.append((c.page + 1, a_id))
    if set(spans_of) - {a for _, a in starts}:
        raise ValueError(f"{out} ne correspond pas à ce volume : relancer ia-build")
    rights = ip.book_image_rights(_sheet(cfg, root), t0)  # type: ignore[arg-type]
    run = Run(
        id="run_pairs_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "djvu_sha256": djvu.sha256,
            "rule": "plate_title",
            "triage": "I2 passage_triage",
        },
        started_at=t0,
    )
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.glob("pair_*.jpg"):
        old.unlink()

    found = []
    empty_pages: list[int] = []
    rejected: Counter[str] = Counter()
    for view in sorted({*cfg.extra_plate_pages, *plate_views}):
        lines = _lines(pages[view - 1])
        page, url = ip.page_image(client, cfg.identifier, view)
        kept = []
        for r in detect_regions(page, [(ln.text, ln.bbox) for ln in lines]):
            if r.rejected:
                rejected[r.rejected] += 1
            elif r.bbox[2] - r.bbox[0] <= cfg.min_image_width:
                rejected["narrow_strip"] += 1
            else:
                kept.append(r)
        if not kept:
            empty_pages.append(view)
            continue
        caption = caption_lines(lines)
        key, why = match_title(caption, by_title)
        if len(kept) > 1:
            key, why = None, "plusieurs images sur la page de la planche"
        found.append((view, page, url, kept, caption, key, why))
    times = Counter(f[5] for f in found if f[5])

    pairs: list[ImagePair] = []
    turned = 0
    for view, page, url, regions, caption, key, why in found:
        if key and times[key] > 1:
            key, why = None, "même titre sur plusieurs planches"
        if key in doubts:
            key, why = None, f"frontières du chapitre incertaines, {doubts[key]}"
        if key and not spans_of.get(key):
            key, why = None, "chapitre sans passage lié"
        text = " / ".join(ln.text for ln in caption)
        # non résolu : le chapitre qui contient la planche n'est qu'un candidat
        around = [a for v, a in starts if v <= view][-1:]
        turn = quarter_turn(caption, pages[view - 1].width, pages[view - 1].height)
        for r in regions:
            pid = "pair_" + _sha(f"{cfg.identifier}|{view}|{[round(v, 3) for v in r.bbox]}")[:12]
            rel = f"images/{pid}.jpg"
            crop = ip.crop(page, r.bbox)
            if turn is not None:
                crop = crop.transpose(turn)
                turned += 1
            crop.save(out / rel, quality=90)
            expl = "titre de la planche égal au titre du chapitre" if key else why
            if turn is not None:
                expl += " ; planche en travers, découpe redressée d'un quart de tour"
            pairs.append(
                ImagePair(
                    id=pid,
                    artwork_id=key,
                    candidate_artwork_ids=[key] if key else around,
                    figure=PageFigure(
                        view=view,
                        bbox=r.bbox,
                        score=r.score,
                        source_image_url=url,
                        viewer_url=f"{IA_BASE}/details/{cfg.identifier}/page/n{view - 1}/mode/1up",
                        local_path=rel,
                        caption=text,
                    ),
                    span_ids=spans_of[key] if key else [],
                    evidence=Evidence(
                        mechanism="plate_title",
                        quoted_heading=text,
                        explanation=expl + (f" ; {r.doubt}" if r.doubt else "") + " ; non vérifié.",
                    ),
                    status=LinkStatus.machine_proposed
                    if key and not r.doubt
                    else LinkStatus.unresolved,
                    rights=rights,
                    run_id=run.id,
                )
            )

    triaged = {i: triage.classify(spans[i], rules) for p in pairs for i in p.span_ids}
    for p in pairs:
        p.passages = [triaged[i] for i in p.span_ids]
    export.write_jsonl(out / "pairs.jsonl", pairs)
    export.write_jsonl(out / "pairs_runs.jsonl", [run])
    labels = {a.id: a.catalogue_number for a in artworks}
    sheet_path = ip.contact_sheet(out, pairs, labels)
    proposed = [p for p in pairs if p.status == LinkStatus.machine_proposed]
    with_image = {p.artwork_id for p in proposed}
    report = {
        "catalogue": cfg.id,
        "chapters": len(chapters),
        "plate_pages": len(found),
        "pages_without_image": empty_pages,
        "images": len(pairs),
        "images_turned": turned,
        "pairs_proposed": len(proposed),
        "pairs_unresolved": len(pairs) - len(proposed),
        "unresolved_reasons": [
            {"view": p.figure.view, "caption": p.figure.caption, "why": p.evidence.explanation}
            for p in pairs
            if p.status == LinkStatus.unresolved
        ],
        "chapters_without_image": [a.title for a in artworks if a.id not in with_image],
        "regions_rejected": dict(rejected),
        "passages_in_pairs": len(triaged),
        "passage_categories": dict(Counter(t.category for t in triaged.values())),
        "contact_sheet": str(sheet_path),
        "client_requests": client.requests,
    }
    export.dump_json(out / "pairs_report.json", report)
    return report
