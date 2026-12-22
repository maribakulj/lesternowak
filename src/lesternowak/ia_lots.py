"""Voie `ia_djvu_lots` : catalogue de vente à notices de lot et planches séparées.

Une notice : intitulé d'artiste (« BOUCHER » puis « (FRANÇOIS) »), numéro de lot, titre,
description, fiche technique, apparat en petits caractères, cadre. Les reproductions sont sur des
planches hors texte qui ne portent qu'un numéro. Le lien image -> notice passe par ce **numéro lu
sous l'image** (`plate_caption_number`), jamais par la position. Tout ce qui dépend du volume vient
de `config/catalogues/<id>.yaml`. Aucun texte n'est produit : les passages sont des extraits exacts
de l'OCR.

Numéro de notice (les annotations manuscrites de l'exemplaire en masquent beaucoup) :
- `read` : ligne centrée faite du seul numéro, cohérente avec la séquence croissante ;
- `sequence` : illisible, mais les numéros lus de part et d'autre ne laissent qu'une valeur par
  notice (déduction de structure, signalée dans la preuve) ;
- sinon inconnu : aucune paire ni aucun lien proposé.
Une notice à deux lignes de dimensions a pu absorber sa voisine : elle est suspecte (`unresolved`).
"""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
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
from lesternowak.page_images import Box, detect_regions

ROUTE = "ia_djvu_lots"
# zone d'un numéro de lot (centre de la ligne) et marges des annotations manuscrites
NUMBER_ZONE = (0.38, 0.66)
TITLE_ZONE = (0.28, 0.75)
MARGINS = (0.2, 0.74)
CAPTION_ABOVE, CAPTION_BELOW = 0.015, 0.09  # autour du bas de l'image
SIDE_INSIDE, SIDE_OUTSIDE, SIDE_MIDDLE = 0.01, 0.12, 0.06  # numéro d'une planche en travers
NUMBER_LINE = re.compile(r"\W{0,2}(?P<num>\d{1,3})\s?(?P<sfx>bis|his|ter)?\W{0,2}")
# « 36his eX b », « 3ghis » : la mention bis survit quand le reste est brouillé
BIS_LINE = re.compile(r"\W{0,2}(?:(?P<num>\d{1,3})\s?|\S{1,3}?)(?P<sfx>bis|his|ter)\b.{0,6}")
# numéro entouré de bruit (« 100 p00%° », « | 115 À ») : un seul mot numérique, au centre
NOISY_WORD = re.compile(r"\W{0,2}(?P<num>\d{2,3})\W{0,2}(?P<sfx>)")
NOISY_REJECT = re.compile(r"\bn[°os]|\bpp?\.|[^\W\d_]{4}|\d{4}")
CAPTION_NUMBER = re.compile(r"\s*(?P<num>\d{1,3})(?:\s?(?P<sfx>bis|ter))?\s*")


@dataclass
class LotConfig:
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
    artist_line: re.Pattern
    artist_next: re.Pattern
    header_extra: re.Pattern  # ligne de naissance et mort
    technical_start: re.Pattern
    dimensions: re.Pattern
    frame_start: re.Pattern
    accessory_start: re.Pattern | None = None  # socle, piédestal : ses mesures sont admises
    description_min_chars: int = 55
    plate_max_line_chars: int = 30
    side_captions: bool = False  # planches en travers : numéro lu à droite, à mi-hauteur
    max_plate_distance: int = 0  # vues entre planche et notice au-delà desquelles on s'abstient
    gutter_width: float = 0.0  # bande étroite collée au bord gauche : reliure, pas une image
    max_gap: int = 6
    first_number: int = 1  # premier numéro du volume (suite d'une partie précédente)
    last_number: int = 0  # dernier numéro annoncé par le volume (0 : inconnu)
    artist_lookahead: int = 2  # lignes où chercher « artist_next » sous l'intitulé
    noisy_numbers: bool = False  # lire un numéro malgré les annotations sur sa ligne
    min_chars: int = 6
    min_letter_share: float = 0.55
    min_plausible_share: float = 0.55
    max_symbol_share: float = 0.04
    raw: dict = field(default_factory=dict)


def load_lot_config(path: Path) -> LotConfig:
    d = yaml.safe_load(path.read_text("utf-8"))
    if d.get("source") != "internet_archive" or d.get("route") != ROUTE:
        raise ValueError(f"{path} : seule la voie {ROUTE} est gérée ici")
    sg = d["segmentation"]
    patterns = (
        "running_header",
        "artist_line",
        "artist_next",
        "header_extra",
        "technical_start",
        "dimensions",
        "frame_start",
    )
    numbers = (
        "description_min_chars",
        "plate_max_line_chars",
        "side_captions",
        "max_plate_distance",
        "gutter_width",
        "max_gap",
        "first_number",
        "last_number",
        "artist_lookahead",
        "noisy_numbers",
        "min_chars",
        "min_letter_share",
        "min_plausible_share",
        "max_symbol_share",
    )
    return LotConfig(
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
        accessory_start=re.compile(sg["accessory_start"]) if "accessory_start" in sg else None,
        **{k: re.compile(sg[k]) for k in patterns},
        **{k: sg[k] for k in numbers if k in sg},
    )


# --- segmentation ------------------------------------------------------------------------------


@dataclass
class Lot:
    ordinal: int
    page: int  # indice 0 de la page d'en-tête
    artist: tuple[int, int] | None = None  # offsets de page de l'intitulé
    artist_text: str = ""
    number: int | None = None
    suffix: str = ""
    number_span: tuple[int, int] | None = None
    number_source: str = "unknown"  # read | sequence | unknown
    read_as: int | None = None
    title_lines: list[Line] = field(default_factory=list)
    body: list[tuple[int, str, Block]] = field(default_factory=list)  # page, section, bloc
    dimensions: int = 0
    accessories: int = 0  # socles annoncés dont les mesures ne sont pas encore lues
    described: bool = False  # la description ou la fiche technique a commencé

    @property
    def title(self) -> str:
        return " ".join(ln.text for ln in self.title_lines)

    @property
    def label(self) -> str:
        if self.number is None:
            return ""
        return f"{self.number} {self.suffix}".strip()

    @property
    def suspect(self) -> bool:
        return self.dimensions > 1


def _center(ln: Line) -> float:
    return (ln.bbox[0] + ln.bbox[2]) / 2


def _in_zone(ln: Line) -> bool:
    return NUMBER_ZONE[0] <= _center(ln) <= NUMBER_ZONE[1]


def _margin_noise(blk: Block) -> bool:
    """Annotation manuscrite ou signature d'imprimeur : bloc court dans la marge."""
    return (
        len(blk.lines) == 1
        and len(blk.lines[0].text) <= 20
        and not MARGINS[0] <= _center(blk.lines[0]) <= MARGINS[1]
    )


def _part(blk: Block, lines: list[Line]) -> Block:
    sub = Block(blk.id, union([x.bbox for x in lines]), lines)
    sub.start, sub.end = lines[0].start, lines[-1].end
    return sub


def _without_header(cfg: LotConfig, blk: Block) -> Block | None:
    """Le bloc sans son titre courant : l'OCR y colle parfois le début de la notice."""
    first = blk.lines[0]
    if not (first.bbox[1] < 0.16 and cfg.running_header.search(first.text)):
        return blk
    return _part(blk, blk.lines[1:]) if blk.lines[1:] else None


def _number(ln: Line) -> re.Match | None:
    if not _in_zone(ln):
        return None
    t = ln.text.strip()
    return NUMBER_LINE.fullmatch(t) or BIS_LINE.fullmatch(t)


def _in_volume(cfg: LotConfig, n: int) -> bool:
    return cfg.first_number <= n and (not cfg.last_number or n <= cfg.last_number)


def _noisy_number(cfg: LotConfig, ln: Line) -> re.Match | None:
    """Numéro d'une ligne courte brouillée : un seul mot numérique dans les bornes du volume,
    lui-même dans la zone des numéros. La séquence le valide ensuite comme les autres."""
    if len(ln.text) > 24 or NOISY_REJECT.search(ln.text):
        return None
    hits = [
        m
        for w in ln.words
        if NUMBER_ZONE[0] <= (w.bbox[0] + w.bbox[2]) / 2 <= NUMBER_ZONE[1]
        and (m := NOISY_WORD.fullmatch(w.text))
        and _in_volume(cfg, int(m["num"]))
    ]
    return hits[0] if len(hits) == 1 else None


def _artist(cfg: LotConfig, blocks: list[Block]) -> set[int]:
    """Offsets de début des lignes qui sont un intitulé d'artiste."""
    lines = [ln for b in blocks for ln in b.lines]
    found = set()
    for i, a in enumerate(lines):
        if not cfg.artist_line.match(a.text):
            continue
        for b in lines[i + 1 : i + 1 + cfg.artist_lookahead]:
            if cfg.artist_line.match(b.text):
                break  # intertitre de section (« PASTELS ») avant l'intitulé
            if cfg.artist_next.search(b.text):
                found.add(a.start)
                break
    return found


def _split_suffix(ln: Line, lines: list[Line]) -> str:
    """« bis » imprimé sur sa propre ligne, à la hauteur du numéro."""
    for other in lines:
        word = other.text.strip().lower()
        if word in ("bis", "ter") and _in_zone(other) and abs(other.bbox[1] - ln.bbox[1]) < 0.02:
            return word
    return ""


def segment_lots(pages: list[AltoPage], cfg: LotConfig) -> list[Lot]:
    lots: list[Lot] = []
    cur: Lot | None = None
    for pi in range(cfg.first_page - 1, min(cfg.last_page, len(pages))):
        blocks = [
            b
            for blk in sorted(pages[pi].blocks, key=lambda b: b.lines[0].bbox[1])
            if (b := _without_header(cfg, blk))
            and not (_margin_noise(b) and not cfg.dimensions.search(b.lines[0].text))
        ]
        # page sans texte suivi : planche ou page blanche
        if not any(len(ln.text) > cfg.plate_max_line_chars for b in blocks for ln in b.lines):
            continue
        artists = _artist(cfg, blocks)
        lines = [ln for b in blocks for ln in b.lines]
        for blk in blocks:
            body: list[Line] = []
            for ln in blk.lines:
                text = ln.text.strip()
                if ln.start in artists:
                    cur = Lot(len(lots) + 1, pi, (ln.start, ln.end), ln.text)
                    lots.append(cur)
                    continue
                if cur is None:
                    continue
                num = _number(ln)
                if cfg.noisy_numbers:
                    num = num or _noisy_number(cfg, ln)
                    # un nombre hors des bornes du volume n'ouvre pas de notice (renvoi de page)
                    if num and num["num"] and not _in_volume(cfg, int(num["num"])):
                        num = None
                # second lot d'une page : un numéro après une fiche technique complète
                # volume bruité : le numéro qui suit exactement ouvre aussi une notice, même
                # si la fiche technique de la précédente n'a pas été reconnue
                follows = (
                    cfg.noisy_numbers
                    and num
                    and cur.described
                    and cur.read_as is not None
                    and num["num"] == str(cur.read_as + 1)
                )
                if num and (cur.dimensions or follows) and not cfg.dimensions.search(text):
                    cur = Lot(len(lots) + 1, pi, cur.artist, cur.artist_text)
                    lots.append(cur)
                if not cur.described:
                    # volume bruité : des restes d'annotations ne sont pas un titre
                    junk = cfg.noisy_numbers and not any(
                        re.search(r"[^\W\d_]{4}", x.text) for x in cur.title_lines
                    )
                    if num and cur.number_span is None and (not cur.title_lines or junk):
                        cur.title_lines.clear()
                        cur.number_span = (ln.start, ln.end)
                        cur.read_as = int(num["num"]) if num["num"] else None
                        sfx = num["sfx"] or _split_suffix(ln, lines)
                        cur.suffix = "bis" if sfx == "his" else sfx
                        continue
                    if text.lower() in ("bis", "ter") and _in_zone(ln):
                        cur.suffix = text.lower()
                        continue
                    if cfg.artist_next.search(text) or cfg.header_extra.search(text):
                        continue
                    if not (
                        len(text) >= cfg.description_min_chars or cfg.technical_start.search(text)
                    ):
                        if (
                            sum(c.isalpha() for c in text) >= 4
                            and TITLE_ZONE[0] <= _center(ln) <= TITLE_ZONE[1]
                        ):
                            cur.title_lines.append(ln)
                        continue
                    cur.described = True
                if cfg.accessory_start and cfg.accessory_start.search(text):
                    cur.accessories += 1
                if cfg.dimensions.search(text):
                    if cur.accessories and cur.dimensions:
                        cur.accessories -= 1
                    else:
                        cur.dimensions += 1
                body.append(ln)
            if body and cur is not None:
                sub = _part(blk, body)
                cur.body.append((pi, _section(cfg, cur, body), sub))
    number_lots(lots, cfg.max_gap, cfg.last_number, cfg.first_number)
    return lots


def _section(cfg: LotConfig, lot: Lot, lines: list[Line]) -> str:
    """Partie de la notice d'un bloc, d'après sa première ligne et ce qui précède."""
    head = lines[0].text.strip()
    if cfg.frame_start.search(head):
        return "frame"
    if any(cfg.dimensions.search(ln.text) for ln in lines):
        return "technical"
    if lot.dimensions:
        return "apparatus"
    started = any(s == "technical" for _, s, b in lot.body if _ >= lot.page)
    if cfg.technical_start.search(head) or started:
        return "technical"
    return "description"


def number_lots(lots: list[Lot], max_gap: int, last_number: int = 0, first_number: int = 1) -> None:
    """Valide les numéros lus par la séquence, puis déduit ceux qu'elle impose."""
    last, last_at = (first_number - 1, ""), -1
    reads = [(i, lot.read_as) for i, lot in enumerate(lots) if lot.read_as is not None]
    for i, n in reads:
        lot = lots[i]
        following = next((m for j, m in reads if j > i), None)
        low = last[0] <= n if lot.suffix else last[0] < n
        # un numéro lu qui dépasse le suivant lu est douteux, sauf si le suivant l'est lui-même
        ahead = following is not None and last[0] < following < n and not lot.suffix
        # borne : un numéro par notice écoulée depuis le dernier lu, plus l'écart toléré
        bound = last[0] + (i - last_at) + max_gap
        if low and n <= bound and not ahead and (n, lot.suffix) != last:
            lot.number, lot.number_source, last, last_at = n, "read", (n, lot.suffix), i
    anchors = [-1] + [i for i, lot in enumerate(lots) if lot.number is not None]
    ends = [(i, lots[i].number, lots[i].suffix) for i in anchors[1:]]
    if last_number:  # borne de fin : « … à 91 » imprimé dans le volume
        ends.append((len(lots), last_number + 1, ""))
    a, before = -1, first_number - 1
    for b, after, suffix in ends:
        gap = [lot for lot in lots[a + 1 : b] if not lot.suffix]
        missing = after - before - (0 if suffix else 1)
        if gap and len(gap) == missing and len(gap) == b - a - 1:
            for k, lot in enumerate(gap, 1):
                lot.number, lot.number_source = before + k, "sequence"
        a, before = b, after
    # « bis » lisible mais numéro brouillé : il suit le lot simple de même numéro
    for prev, lot in itertools.pairwise(lots):
        if lot.number is None and lot.suffix and prev.number is not None and not prev.suffix:
            lot.number, lot.number_source = prev.number, "sequence"


def lot_id(cfg: LotConfig, lot: Lot) -> tuple[str, str]:
    key = lot.label.replace(" ", "") if lot.number is not None else ""
    local = f"{cfg.id}#{key}" if key else f"{cfg.id}#?{lot.ordinal}"
    return "loc_" + _sha(local)[:12], local


# --- tranche -----------------------------------------------------------------------------------


def build_lot_volume(cfg: LotConfig, client: IAClient, out: Path, root: Path = Path(".")) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    meta_f = client.metadata(cfg.identifier)
    djvu = client.djvu(cfg.identifier)
    ia_meta = json.loads(meta_f.body).get("metadata", {})
    pages = parse_djvu(djvu.body)
    lots = segment_lots(pages, cfg)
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
            "rule": "E1 lot_notice_structure",
            "text_fidelity": "ocr_raw",
        },
        started_at=t0,
    )
    used = sorted({lot.page for lot in lots} | {pi for lot in lots for pi, _, _ in lot.body})
    assets = {
        pi: SourceAsset(
            id="ia_" + _sha(f"{cfg.identifier}|{pi + 1}|{pages[pi].text}")[:12],
            url=f"{IA_BASE}/details/{cfg.identifier}/page/n{pi}/mode/1up",
            sha256=_sha(pages[pi].text),
            captured_at=datetime.fromisoformat(djvu.captured_at),
            media_type="text/plain; charset=utf-8; source=djvu.xml (texte canonique de la page)",
            local_path=str(djvu.path),
        )
        for pi in used
    }
    spans: dict[str, Span] = {}
    artworks: list[ArtworkRef] = []
    links: list[Link] = []
    for lot in lots:
        a_id, local_id = lot_id(cfg, lot)
        txt = pages[lot.page].text

        def attr(kind: str, a: int, b: int, value, *, pi: int = lot.page) -> dict:
            return {
                "kind": kind,
                "asset_id": assets[pi].id,
                "char_start": a,
                "char_end": b,
                "text": pages[pi].text[a:b],
                "value": value,
            }

        attrs = []
        if lot.number_span:
            kind = (
                "catalogue_number" if lot.number_source == "read" else "catalogue_number_unreliable"
            )
            attrs.append(
                attr(
                    kind,
                    *lot.number_span,
                    {"catalogue": cfg.catalogue, "number": lot.number, "read_as": lot.read_as},
                )
            )
        attrs += [attr("title", ln.start, ln.end, ln.text) for ln in lot.title_lines]
        heading = f"{lot.label or '(?)'}. — {lot.title}"
        flags = (
            (["number_from_sequence"] if lot.number_source == "sequence" else [])
            + (["number_unknown"] if lot.number is None else [])
            + (["second_dimensions_line"] if lot.suspect else [])
            + ([] if lot.title_lines else ["title_missing"])
        )
        artworks.append(
            ArtworkRef(
                id=a_id,
                catalogue_number=lot.label,
                artwork_local_id=local_id,
                local_label=heading,
                artist_heading=txt[slice(*lot.artist)] if lot.artist else None,
                title=lot.title,
                local_attributes=attrs,
                flags=flags,
                resolution=Resolution(
                    status="unresolved", reason="[sans référentiel] aucun référentiel chargé"
                ),
            )
        )
        rights = rights_text + nb.aic_image_rights(None, t0, "droits portés par les paires d'image")
        para = 0
        for pi, section, blk in lot.body:
            text = pages[pi].text[blk.start : blk.end]
            if len(text.strip()) < cfg.min_chars:
                continue
            flag = nb.text_quality(cfg, text)  # type: ignore[arg-type]
            sid = "spn_" + _sha(f"{assets[pi].id}|{blk.start}|{blk.end}|{text}")[:12]
            spans[sid] = Span(
                id=sid,
                asset_id=assets[pi].id,
                section_label=f"notice {lot.label or '?'} · {section}",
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
            para += 1
            # fiche technique : surtout des nombres, liée même si la part de lettres est faible
            if flag and not (section == "technical" and flag == "low_letter_share"):
                continue
            doubt = lot.number is None or lot.suspect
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
                            explanation=f"E1 : passage ({section}) de la notice de lot, rattaché "
                            "par la structure ; non validé."
                            + (" Numéro inconnu ou notice suspecte." if doubt else ""),
                        )
                    ],
                    status=LinkStatus.unresolved if doubt else LinkStatus.machine_proposed,
                    rights=rights,
                    run_id=run.id,
                )
            )
    page_of = {a.id: pi for pi, a in assets.items()}
    for sp in spans.values():
        assert pages[page_of[sp.asset_id]].text[sp.char_start : sp.char_end] == sp.text, sp.id

    out.mkdir(parents=True, exist_ok=True)
    export.write_jsonl(out / "artworks.jsonl", artworks)
    export.write_jsonl(out / "spans.jsonl", list(spans.values()))
    export.write_jsonl(out / "links.jsonl", links)
    export.write_jsonl(out / "assets.jsonl", list(assets.values()))
    export.write_jsonl(out / "runs.jsonl", [run])
    export.write_jsonl(out / "rights.jsonl", rights_text)
    numbers = [lot.number for lot in lots if lot.number is not None]
    labels = Counter(lot.label for lot in lots if lot.number is not None)
    report = {
        "catalogue": cfg.id,
        "identifier": cfg.identifier,
        "notices": len(lots),
        "numbers": dict(Counter(lot.number_source for lot in lots)),
        "missing_numbers": sorted(
            set(range(cfg.first_number, max(numbers, default=0) + 1)) - set(numbers)
        ),
        "duplicate_labels": sorted(k for k, v in labels.items() if v > 1),
        "suffixed": [lot.label for lot in lots if lot.suffix],
        "suspect_second_dimensions": [lot.label for lot in lots if lot.suspect],
        "without_title": [lot.label for lot in lots if not lot.title_lines],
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
class Caption:
    text: str  # ligne(s) exacte(s) sous l'image, « » si l'OCR n'a rien lu
    label: str | None  # numéro lu (« 39 bis ») ; None : pas de numéro lisible et unique


def read_caption(
    bbox: Box, lines: list[Line], next_top: float = 1.0, side: bool = False
) -> Caption:
    """Lignes OCR sous l'image ; un numéro n'est retenu que s'il est seul et bien formé. `side` :
    si rien n'est écrit dessous, un numéro seul à droite, à mi-hauteur (planche en travers)."""
    under = [
        ln
        for ln in lines
        if bbox[3] - CAPTION_ABOVE <= ln.bbox[1] <= min(bbox[3] + CAPTION_BELOW, next_top)
        and bbox[0] <= _center(ln) <= bbox[2]
    ]
    hits = [(ln, m) for ln in under if (m := CAPTION_NUMBER.fullmatch(ln.text))]
    if side and not under:
        middle = (bbox[1] + bbox[3]) / 2
        hits = [
            (ln, m)
            for ln in lines
            if bbox[2] - SIDE_INSIDE <= _center(ln) <= bbox[2] + SIDE_OUTSIDE
            and abs((ln.bbox[1] + ln.bbox[3]) / 2 - middle) <= SIDE_MIDDLE
            and (m := CAPTION_NUMBER.fullmatch(ln.text))
        ]
    if len(hits) == 1:
        ln, m = hits[0]
        return Caption(ln.text, f"{int(m['num'])} {m['sfx'] or ''}".strip())
    return Caption(under[0].text if under else "", None)


@dataclass(frozen=True)
class Plate:
    view: int
    bbox: Box
    score: float
    caption: Caption


def match_plates(
    plates: list[Plate], artworks: list[ArtworkRef]
) -> list[tuple[ArtworkRef | None, str]]:
    """(notice, motif de non-résolution) pour chaque planche, par le seul numéro de légende."""
    by_label: dict[str, list[ArtworkRef]] = {}
    for a in artworks:
        if a.catalogue_number:
            by_label.setdefault(a.catalogue_number, []).append(a)
    times = Counter(p.caption.label for p in plates if p.caption.label)
    out = []
    for p in plates:
        label = p.caption.label
        found = by_label.get(label or "", [])
        if label is None:
            why = (
                "légende sous l'image sans numéro lisible"
                if p.caption.text
                else "aucun texte reconnu sous l'image"
            )
        elif times[label] > 1:
            why = f"numéro {label} lu sur plusieurs images"
        elif not found:
            why = f"numéro {label} sans notice de même numéro"
        elif len(found) > 1:
            why = f"numéro {label} porté par plusieurs notices"
        elif "second_dimensions_line" in found[0].flags:
            why = "notice suspecte (deux lignes de dimensions)"
        else:
            why = ""
        out.append((found[0] if len(found) == 1 and times[label] == 1 else None, why))
    return out


def build_lot_pairs(cfg: LotConfig, client: IAClient, out: Path, root: Path = Path(".")) -> dict:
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
    rights = ip.book_image_rights(_sheet(cfg, root), t0)  # type: ignore[arg-type]
    run = Run(
        id="run_pairs_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "djvu_sha256": djvu.sha256,
            "rule": "plate_caption_number",
            "triage": "I2 passage_triage",
        },
        started_at=t0,
    )
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.glob("pair_*.jpg"):
        old.unlink()

    plates: list[Plate] = []
    urls: dict[int, str] = {}
    empty_pages: list[int] = []  # sans texte suivi ni image : versos blancs
    rejected: Counter[str] = Counter()
    last = min(cfg.last_page, len(pages))
    writing: dict[tuple[int, Box], str] = {}  # planches peut-être faites d'écriture seule
    for view in range(cfg.first_page, last + 1):
        lines = [ln for b in pages[view - 1].blocks for ln in b.lines]
        if any(len(ln.text) > cfg.plate_max_line_chars for ln in lines):
            continue  # page de texte : ses taches de marge ne sont pas des reproductions
        page, urls[view] = ip.page_image(client, cfg.identifier, view)
        regions = detect_regions(page, [(ln.text, ln.bbox) for ln in lines])
        rejected.update(r.rejected for r in regions if r.rejected)
        kept = []
        for r in regions:
            if r.rejected:
                continue
            x0, _, x1, _ = r.bbox
            if x0 <= 0.05 and x1 - x0 <= cfg.gutter_width:
                rejected["gutter"] += 1
                continue
            kept.append(r)
        if not kept:
            empty_pages.append(view)
        for r in kept:
            next_top = min((o.bbox[1] for o in kept if o.bbox[1] > r.bbox[3]), default=1.0)
            caption = read_caption(r.bbox, lines, next_top, cfg.side_captions)
            plate = Plate(view, r.bbox, r.score, caption)
            assert plate.caption.text == "" or plate.caption.text in pages[view - 1].text
            plates.append(plate)
            if r.doubt:
                writing[(view, r.bbox)] = r.doubt

    # vue d'en-tête de chaque notice : candidats d'une planche non résolue, et contrôle d'écart
    head_view: dict[str, int] = {}
    for lk in links:
        head_view.setdefault(lk.artwork_id, spans[lk.span_id].page_refs[0].view)
    pairs: list[ImagePair] = []
    distances: list[int] = []
    for plate, (art, why) in zip(plates, match_plates(plates, artworks), strict=True):
        key = art.id if art else None
        if key and not why and not spans_of.get(key):
            why = "notice sans passage lié"
        far = cfg.max_plate_distance
        if key and not why and far and abs(plate.view - head_view[key]) > far:
            why = f"numéro {plate.caption.label} : notice à plus de {far} vues de la planche"
            key, art = None, None
        status = LinkStatus.unresolved if why else LinkStatus.machine_proposed
        candidates = [key] if key else []
        if not key:
            before = [a for a, v in head_view.items() if v <= plate.view]
            candidates = before[-1:]
        if art and not why:
            where = "sous l'image"
            beside = any(
                ln.text == plate.caption.text and _center(ln) > plate.bbox[2] - SIDE_INSIDE
                for blk in pages[plate.view - 1].blocks
                for ln in blk.lines
            )
            if cfg.side_captions and beside:
                where = "à droite de l'image (planche en travers)"
            expl = f"numéro {plate.caption.label} lu {where}, égal au numéro de la notice"
            if "number_from_sequence" in art.flags:
                expl += " (numéro de la notice déduit de la séquence, non lu)"
            distances.append(abs(plate.view - head_view[key]))
        else:
            expl = why
        if doubt := writing.get((plate.view, plate.bbox)):
            status = LinkStatus.unresolved
            expl += " ; " + doubt
        pid = (
            "pair_"
            + _sha(f"{cfg.identifier}|{plate.view}|{[round(v, 3) for v in plate.bbox]}")[:12]
        )
        rel = f"images/{pid}.jpg"
        page, url = ip.page_image(client, cfg.identifier, plate.view)
        ip.crop(page, plate.bbox).save(out / rel, quality=90)
        pairs.append(
            ImagePair(
                id=pid,
                artwork_id=key,
                candidate_artwork_ids=candidates,
                figure=PageFigure(
                    view=plate.view,
                    bbox=plate.bbox,
                    score=plate.score,
                    source_image_url=url,
                    viewer_url=f"{IA_BASE}/details/{cfg.identifier}/page/n{plate.view - 1}"
                    "/mode/1up",
                    local_path=rel,
                    caption=plate.caption.text,
                ),
                span_ids=spans_of.get(key, []) if key else [],
                evidence=Evidence(
                    mechanism="plate_caption_number",
                    quoted_heading=plate.caption.text,
                    explanation=expl + " ; non vérifié.",
                ),
                status=status,
                rights=rights,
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
    with_image = {p.artwork_id for p in pairs if p.artwork_id}
    chars: Counter[str] = Counter()
    for i, t in triaged.items():
        chars[t.category] += len(spans[i].text)
    flags = {a.id: a.flags for a in artworks}
    report = {
        "catalogue": cfg.id,
        "notices": len(artworks),
        "plate_pages": len({p.view for p in plates}),
        "pages_without_text_or_image": len(empty_pages),
        "images": len(pairs),
        "captions_read": sum(p.caption.label is not None for p in plates),
        "pairs_proposed": len(proposed),
        "pairs_proposed_notice_number_from_sequence": sum(
            "number_from_sequence" in flags[p.artwork_id] for p in proposed
        ),
        "pairs_unresolved": len(pairs) - len(proposed),
        "unresolved_reasons": [
            {"view": p.figure.view, "caption": p.figure.caption, "why": p.evidence.explanation}
            for p in pairs
            if p.status == LinkStatus.unresolved
        ],
        "max_view_distance_plate_notice": max(distances, default=0),
        "notices_with_image": len(with_image),
        "regions_rejected": dict(rejected),
        "passage_categories": dict(Counter(t.category for t in triaged.values())),
        "passage_category_chars": dict(chars),
        "contact_sheet": str(sheet_path),
        "client_requests": client.requests,
    }
    export.dump_json(out / "pairs_report.json", report)
    return report
