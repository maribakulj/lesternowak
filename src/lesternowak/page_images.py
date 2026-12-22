"""Détection des reproductions sur une page numérisée (lot I1), sans modèle ni réseau.

Principe : l'« encre » est tout pixel nettement plus sombre que le papier ; on efface les lignes
OCR qui sont du vrai texte ; chaque composante dense restante est une région d'image candidate.
Toutes les régions sont rendues, les rejetées avec leur raison. Les boîtes sont normalisées 0-1,
origine en haut à gauche, comme celles de l'OCR.
"""

from __future__ import annotations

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


@dataclass(frozen=True)
class Region:
    bbox: Box
    score: float  # part de cellules encrées dans la boîte (0-1) ; pas une probabilité
    rejected: str | None = None  # too_small | thin | text_like | sparse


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
    return sorted(_merge(found, erased, grown, w, h), key=lambda r: (r.bbox[1], r.bbox[0]))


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
