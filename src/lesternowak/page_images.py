"""Détection des reproductions sur une page numérisée (lot I1), sans modèle ni réseau.

Principe : l'« encre » est tout pixel nettement plus sombre que le papier ; on efface les lignes
OCR qui sont du vrai texte ; chaque composante dense restante est une région d'image candidate.
Toutes les régions sont rendues, les rejetées avec leur raison. Les boîtes sont normalisées 0-1,
origine en haut à gauche, comme celles de l'OCR.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from PIL import Image

Box = tuple[float, float, float, float]

WORK_WIDTH = 700  # la page est ramenée à cette largeur : les seuils ci-dessous en dépendent
CELL = 4  # côté de la cellule de la grille, en pixels de travail
INK_DELTA = 22  # niveaux de gris sous le papier
CELL_INK = 0.10  # part de pixels d'encre pour qu'une cellule compte
MARGIN = 0.03  # bord de page ignoré (ombre de reliure)
MIN_AREA = 0.012  # part de la page
MIN_FILL = 0.25  # part de cellules encrées dans la boîte
MIN_SIDE = 0.05  # ni filet ni ombre : chaque côté, en part de la largeur ou de la hauteur
TEXT_MAX_HEIGHT = 0.07  # part de la hauteur de page
TEXT_MIN_ASPECT = 4.0  # largeur / hauteur en pixels
HEADER_SLACK = 0.02  # un en-tête « au-dessus » peut mordre d'autant sur le haut de l'image
# recoller une image coupée par l'effacement de l'écriture qu'elle contient
MERGE_MAX_GAP = 0.03  # part de la hauteur de page
MERGE_WIDTH_RATIO = 0.85
# deux boîtes gardées qui se recouvrent d'au moins cette part de la plus petite : une seule image
NESTED_SHARE = 0.5
SAME_ROW = 0.02  # deux en-têtes à la même hauteur : notices côte à côte
# découpe vide : presque aucune variation de gris (les deux seuils ensemble, pour garder les
# reproductions très sombres ou les dessins très pâles)
BLANK_STD = 13
BLANK_RANGE = 70  # écart entre les centiles 1 et 99
# tampon de bibliothèque : petite région dont l'écriture nomme une bibliothèque
# tranche du livre, reliure, ombre : bande très allongée qui touche la limite de la zone analysée
EDGE_REACH = MARGIN + 0.02
EDGE_MAX_WIDTH = 0.12  # petit côté, en part de la largeur (bande verticale) ou de la hauteur
EDGE_MIN_ASPECT = 3.0  # grand côté / petit côté, en pixels
# écriture seule (mot de titre, page de texte, lettre manuscrite, registre) : voir `_text_kind`
LETTERING_COVER = 0.5  # part de la région sous les boîtes des lignes OCR : rejet
LETTERING_MAX_INK = 0.5  # au-dessus, l'OCR lit du bruit dans une image tonale : rien n'est conclu
DOUBT_COVER = 0.25  # avec au moins DOUBT_WORDS mots lus : `unresolved`
DOUBT_WORDS = 3
DOUBT_MAX_INK = 0.45
TEXT_DELTA = 35  # niveaux de gris sous le papier : traits francs, pour les profils de lignes
TEXT_MAX_INK = 0.2  # fond presque entièrement à la couleur du papier
TEXT_RULE_SHARE = 0.6  # colonne encrée sur cette part de la hauteur : filet de tableau, ôté
TEXT_ROW_INK = 0.01  # en dessous, la rangée est un interligne
TEXT_MIN_BAND = 4  # pixels de travail : hauteur minimale d'une ligne
TEXT_MIN_GAP = 0.10  # part de rangées d'interligne
TEXT_MIN_CROSSINGS = 6  # traits rencontrés par une rangée (croquis au trait : 3 à 5)
TEXT_MIN_BANDS = 4  # à 3 lignes, exiger en plus beaucoup d'interligne (TEXT_FEW_GAP)
TEXT_FEW_GAP = 0.3
TEXT_BAND_HEIGHT = 0.06  # plus haute ligne, en part de la hauteur de page : rejet
DOUBT_BAND_HEIGHT = 0.09  # même profil, moins net : `unresolved`
# tableau manuscrit à filets : traits très nombreux sur un fond presque nu
TABLE_MAX_INK = 0.1
TABLE_MIN_CROSSINGS = 20
STAMP_MAX_AREA = 0.08
STAMP_WORDS = re.compile(r"(?i)\b(library|biblioth[eè]que|bibliothek|foundations)\b")


@dataclass(frozen=True)
class Region:
    bbox: Box
    score: float  # part de cellules encrées dans la boîte (0-1) ; pas une probabilité
    # too_small | thin | text_like | sparse | blank | edge_strip | library_stamp
    # | lettering | text_lines
    rejected: str | None = None
    doubt: str = ""  # région gardée mais peut-être faite d'écriture seule : paire `unresolved`


def is_text_line(text: str, bbox: Box) -> bool:
    """Ligne OCR qu'on peut effacer : peu haute et faite surtout de lettres ou de chiffres."""
    alnum = sum(c.isalnum() for c in text)
    return bbox[3] - bbox[1] < 0.03 and alnum >= 4 and alnum / len(text) > 0.55


def _components(grid: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Boîtes (x0, y0, x1, y1), bornes incluses, des composantes 4-connexes."""
    h, w = grid.shape
    seen = ~grid
    out = []
    for y, x in zip(*np.nonzero(grid), strict=True):
        if seen[y, x]:
            continue
        seen[y, x] = True
        stack = [(int(y), int(x))]
        x0, y0, x1, y1 = int(x), int(y), int(x), int(y)
        while stack:
            i, j = stack.pop()
            x0, y0, x1, y1 = min(x0, j), min(y0, i), max(x1, j), max(y1, i)
            for p, q in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if 0 <= p < h and 0 <= q < w and not seen[p, q]:
                    seen[p, q] = True
                    stack.append((p, q))
        out.append((x0, y0, x1, y1))
    return out


def _reject(width: float, height: float, aspect: float, fill: float) -> str | None:
    """`width`, `height` en part de page ; `aspect` = largeur / hauteur en pixels."""
    if height < TEXT_MAX_HEIGHT and aspect > TEXT_MIN_ASPECT:
        return "text_like"
    if width < MIN_SIDE or height < MIN_SIDE:
        return "thin"
    if width * height < MIN_AREA:
        return "too_small"
    if fill < MIN_FILL:
        return "sparse"
    return None


def detect_regions(image: Image.Image, lines: Iterable[tuple[str, Box]]) -> list[Region]:
    """Régions d'encre hors texte, de haut en bas puis de gauche à droite."""
    w = WORK_WIDTH
    h = round(image.height * w / image.width)
    a = np.asarray(image.convert("L").resize((w, h)), dtype=np.float32)
    paper = np.percentile(a[int(h * 0.05) : int(h * 0.95), int(w * 0.1) : int(w * 0.9)], 85)
    # niveau du papier colonne par colonne : l'ombre de reliure assombrit des colonnes entières
    local = np.minimum(np.percentile(a, 90, axis=0), paper)
    ink = a < local - INK_DELTA
    lines = list(lines)
    erased = [box for text, box in lines if is_text_line(text, box)]
    for x0, y0, x1, y1 in erased:
        ink[
            max(0, int(y0 * h) - 3) : int(y1 * h) + 4, max(0, int(x0 * w) - 5) : int(x1 * w) + 6
        ] = False
    mx, my = int(MARGIN * w), int(MARGIN * h)
    ink[:my] = ink[h - my :] = False
    ink[:, :mx] = ink[:, w - mx :] = False

    gh, gw = h // CELL, w // CELL
    cells = ink[: gh * CELL, : gw * CELL].reshape(gh, CELL, gw, CELL).mean((1, 3)) > CELL_INK
    # dilatation d'une cellule pour relier les traits d'une gravure claire
    pad = np.pad(cells, 1)
    grown = np.zeros_like(cells)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            grown |= pad[dy : dy + gh, dx : dx + gw]

    found: list[tuple[tuple[int, int, int, int], Region]] = []
    for x0, y0, x1, y1 in _components(grown):
        # boîte resserrée sur les cellules réellement encrées (sans la dilatation)
        ys, xs = np.nonzero(cells[y0 : y1 + 1, x0 : x1 + 1])
        if not len(ys):
            continue
        cx0, cy0 = x0 + int(xs.min()), y0 + int(ys.min())
        cx1, cy1 = x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1
        box = (cx0 * CELL / w, cy0 * CELL / h, cx1 * CELL / w, cy1 * CELL / h)
        if (box[2] - box[0]) * (box[3] - box[1]) < MIN_AREA / 4:
            continue  # poussière : pas même consignée
        cbox = (cx0, cy0, cx1, cy1)
        found.append((cbox, _region(cbox, grown, w, h)))
    stamps = [box for text, box in lines if STAMP_WORDS.search(text)]
    regions = [
        _writing(_discard(r, a, stamps), a, paper, lines)
        for r in _union_overlapping(_merge(found, erased, grown, w, h))
    ]
    return sorted(regions, key=lambda r: (r.bbox[1], r.bbox[0]))


def _discard(region: Region, gray: np.ndarray, stamps: list[Box]) -> Region:
    """Écarte d'une région gardée les découpes vides, les bandes de bord et les tampons."""
    if region.rejected:
        return region
    x0, y0, x1, y1 = region.bbox
    h, w = gray.shape
    part = gray[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)]
    low, high = np.percentile(part, (1, 99))
    if part.std() < BLANK_STD and high - low < BLANK_RANGE:
        return Region(region.bbox, region.score, "blank")
    if _edge_strip(region.bbox, w, h):
        return Region(region.bbox, region.score, "edge_strip")
    if _area(region.bbox) < STAMP_MAX_AREA and any(
        x0 <= (s[0] + s[2]) / 2 <= x1 and y0 <= (s[1] + s[3]) / 2 <= y1 for s in stamps
    ):
        return Region(region.bbox, region.score, "library_stamp")
    return region


def _writing(region: Region, gray: np.ndarray, paper: float, lines: list) -> Region:
    """Écarte, ou marque d'un doute, une région gardée qui n'est faite que d'écriture."""
    if region.rejected:
        return region
    rejected, doubt = _text_kind(region.bbox, gray, paper, lines)
    return Region(region.bbox, region.score, rejected, doubt)


def _text_kind(box: Box, gray: np.ndarray, paper: float, lines: list) -> tuple[str | None, str]:
    """(motif de rejet, doute). Deux indices, sans modèle : la part de la région que l'OCR lit
    comme des lignes, et le profil horizontal (lignes d'écriture séparées par du papier). Les deux
    exigent un fond clair : une gravure à légende garde des tons, un cadre ou un dessin."""
    x0, y0, x1, y1 = box
    h, w = gray.shape
    part = gray[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)]
    ink = float((part < paper - INK_DELTA).mean())
    cover, words = 0.0, 0
    for text, (a0, b0, a1, b1) in lines:
        upright = (a1 - a0) * w < (b1 - b0) * h  # boîte debout : traits pris pour des lettres
        if not upright and x0 <= (a0 + a1) / 2 <= x1 and y0 <= (b0 + b1) / 2 <= y1:
            cover += max(0.0, min(a1, x1) - max(a0, x0)) * max(0.0, min(b1, y1) - max(b0, y0))
            words += sum(len(t) >= 3 and sum(c.isalpha() for c in t) > 0.7 * len(t)
                         for t in text.split())  # fmt: skip
    cover = min(1.0, cover / _area(box))
    # au moins un mot lu : sinon l'OCR a posé ses boîtes sur les traits d'un dessin
    if words and cover >= LETTERING_COVER and ink < LETTERING_MAX_INK:
        return "lettering", ""
    if ink < TEXT_MAX_INK:
        strokes = part < paper - TEXT_DELTA
        strokes = strokes[:, strokes.mean(0) < TEXT_RULE_SHARE]
        if strokes.shape[1]:
            bands, gap, tallest, crossings = _line_profile(strokes)
            if bands >= 2 and gap >= TEXT_MIN_GAP and crossings >= TEXT_MIN_CROSSINGS:
                enough = bands >= TEXT_MIN_BANDS or (bands == 3 and gap >= TEXT_FEW_GAP)
                if enough and tallest <= TEXT_BAND_HEIGHT * h:
                    return "text_lines", ""
                if tallest <= DOUBT_BAND_HEIGHT * h:
                    return None, "lignes horizontales sur papier nu : écriture seule possible"
            if bands >= 2 and ink < TABLE_MAX_INK and crossings >= TABLE_MIN_CROSSINGS:
                return None, "traits fins et nombreux sur papier nu : registre ou tableau possible"
    if cover >= DOUBT_COVER and words >= DOUBT_WORDS and ink < DOUBT_MAX_INK:
        return None, "l'OCR lit du texte sur une grande part de la région : écriture seule possible"
    return None, ""


def _line_profile(ink: np.ndarray) -> tuple[int, float, int, float]:
    """(lignes, part de rangées d'interligne, plus haute ligne en pixels, traits traversés par une
    rangée : médiane sur les lignes du 9e décile)."""
    on = ink.mean(1) > TEXT_ROW_INK
    edges = np.diff(np.r_[0, on.astype(np.int8), 0])
    starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]
    bands = [(s, e) for s, e in zip(starts, ends, strict=True) if e - s >= TEXT_MIN_BAND]
    crossings = [
        np.percentile((np.diff(ink[s:e].astype(np.int8), axis=1) == 1).sum(1), 90) for s, e in bands
    ]
    return (
        len(bands),
        float((~on).mean()),
        int((ends - starts).max(initial=0)),
        float(np.median(crossings)) if crossings else 0.0,
    )


def _edge_strip(box: Box, w: int, h: int) -> bool:
    """Bande étroite et longue collée au bord gauche/droit (ou haut/bas) de la page."""
    x0, y0, x1, y1 = box
    wide, high = (x1 - x0) * w, (y1 - y0) * h
    side = x0 <= EDGE_REACH or x1 >= 1 - EDGE_REACH
    end = y0 <= EDGE_REACH or y1 >= 1 - EDGE_REACH
    return (side and x1 - x0 <= EDGE_MAX_WIDTH and high >= EDGE_MIN_ASPECT * wide) or (
        end and y1 - y0 <= EDGE_MAX_WIDTH and wide >= EDGE_MIN_ASPECT * high
    )


def _area(b: Box) -> float:
    return (b[2] - b[0]) * (b[3] - b[1])


def _union_overlapping(regions: list[Region]) -> list[Region]:
    """Fond les boîtes gardées qui se recouvrent largement (détail isolé à l'intérieur d'une
    estampe claire, cadre et contenu rendus deux fois). Les rejetées ne sont pas touchées."""
    kept = [r for r in regions if not r.rejected]
    i = 0
    while i < len(kept):
        for j in range(i + 1, len(kept)):
            a, b = kept[i], kept[j]
            inter = max(0.0, min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])) * max(
                0.0, min(a.bbox[3], b.bbox[3]) - max(a.bbox[1], b.bbox[1])
            )
            if inter > NESTED_SHARE * min(_area(a.bbox), _area(b.bbox)):
                box = (
                    min(a.bbox[0], b.bbox[0]),
                    min(a.bbox[1], b.bbox[1]),
                    max(a.bbox[2], b.bbox[2]),
                    max(a.bbox[3], b.bbox[3]),
                )
                kept[i] = Region(box, max(a, b, key=lambda r: _area(r.bbox)).score)
                del kept[j]
                i = 0  # la boîte agrandie peut en recouvrir d'autres
                break
        else:
            i += 1
    return kept + [r for r in regions if r.rejected]


def _region(cbox: tuple[int, int, int, int], grown: np.ndarray, w: int, h: int) -> Region:
    cx0, cy0, cx1, cy1 = cbox
    box = (cx0 * CELL / w, cy0 * CELL / h, cx1 * CELL / w, cy1 * CELL / h)
    fill = float(grown[cy0:cy1, cx0:cx1].mean())
    reason = _reject(box[2] - box[0], box[3] - box[1], (cx1 - cx0) / (cy1 - cy0), fill)
    return Region(box, round(fill, 3), reason)


def _text_in_gap(erased: list[Box], top: float, bottom: float, x0: float, x1: float) -> bool:
    """Une ligne effacée, au moins à moitié aussi large que les morceaux, tombe entre eux."""
    return any(
        top - 0.01 <= (ly0 + ly1) / 2 <= bottom + 0.01
        and min(lx1, x1) - max(lx0, x0) >= 0.5 * (x1 - x0)
        for lx0, ly0, lx1, ly1 in erased
    )


def _merge(found: list, erased: list[Box], grown: np.ndarray, w: int, h: int) -> list[Region]:
    """Recolle deux morceaux superposés, de même largeur et presque jointifs, dont un au moins est
    une image, **et** séparés par du texte effacé : une estampe faite d'écriture est coupée par
    l'effacement. Deux états reproduits l'un sous l'autre, séparés par du papier, restent deux."""
    found = sorted(found, key=lambda f: f[0][1])
    i = 0
    while i < len(found):
        (ax0, ay0, ax1, ay1), a = found[i]
        for j in range(i + 1, len(found)):
            (bx0, by0, bx1, by1), b = found[j]
            common = min(ax1, bx1) - max(ax0, bx0)
            if (
                (a.rejected is None or b.rejected is None)
                and (by0 - ay1) * CELL / h < MERGE_MAX_GAP
                and common >= MERGE_WIDTH_RATIO * max(ax1 - ax0, bx1 - bx0)
                and _text_in_gap(
                    erased,
                    ay1 * CELL / h,
                    by0 * CELL / h,
                    min(ax0, bx0) * CELL / w,
                    max(ax1, bx1) * CELL / w,
                )
            ):
                cbox = (min(ax0, bx0), ay0, max(ax1, bx1), max(ay1, by1))
                found[i] = (cbox, _region(cbox, grown, w, h))
                del found[j]
                break
        else:
            i += 1
    return [r for _, r in found]


# --- rattachement image -> notice ---------------------------------------------------------------


@dataclass(frozen=True)
class NoticeAnchor:
    """Position d'une notice : vue et hauteur de son en-tête, dernière vue où son texte court."""

    key: str
    header_view: int
    header_y: float
    last_view: int
    header_x0: float = 0.0
    header_x1: float = 1.0


@dataclass(frozen=True)
class Attribution:
    key: str | None  # None : non résolu
    candidates: tuple[str, ...]
    rule: str  # header_above | continuation | unresolved
    reason: str = ""


def attribute(view: int, bbox: Box, anchors: Iterable[NoticeAnchor]) -> Attribution:
    """Notice dont l'en-tête précède l'image sur la page, sinon celle qui se poursuit depuis une
    page précédente. `anchors` est dans l'ordre du volume. Jamais de choix entre deux candidats."""
    anchors = list(anchors)
    on_page = sorted((a for a in anchors if a.header_view == view), key=lambda a: a.header_y)
    above = [a for a in on_page if a.header_y <= bbox[1] + HEADER_SLACK]
    if above:
        row = [a for a in above if above[-1].header_y - a.header_y < SAME_ROW]
        if len(row) > 1:  # notices côte à côte : l'en-tête doit surplomber l'image, et lui seul
            over = [a for a in row if min(a.header_x1, bbox[2]) > max(a.header_x0, bbox[0])]
            if len(over) != 1:
                return Attribution(
                    None,
                    tuple(a.key for a in row),
                    "unresolved",
                    "plusieurs en-têtes côte à côte au-dessus de l'image",
                )
            return Attribution(over[0].key, (over[0].key,), "header_above")
        return Attribution(above[-1].key, (above[-1].key,), "header_above")
    earlier = [a for a in anchors if a.header_view < view]
    prev = earlier[-1] if earlier and view <= earlier[-1].last_view else None
    if on_page:
        cands = tuple(a.key for a in (prev, on_page[0]) if a)
        return Attribution(
            None, cands, "unresolved", "image placée avant le premier en-tête de la page"
        )
    if prev:
        return Attribution(prev.key, (prev.key,), "continuation")
    return Attribution(None, (), "unresolved", "aucune notice ne couvre cette page")
