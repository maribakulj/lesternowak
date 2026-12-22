"""Voie `ia_djvu_numbered` : catalogue d'estampes (« N. — TITRE ») Internet Archive -> slice.

Extension minimale de `ia_djvu` : même client, même lecture de `djvu.xml`, mêmes droits de texte ;
seule la segmentation change (entrées numérotées, pas de ligne de crédit). Tout ce qui dépend du
volume vient de `config/catalogues/<id>.yaml`.

Règles (E1, structure de notice) :
- une entrée est un bloc dont la première ligne est « N. — TITRE » (titre en majuscules), ou un
  numéro seul suivi d'un bloc-titre ; les formes bruitées par l'OCR sont tolérées par le motif ;
- le numéro n'est jamais lu aveuglément : il est **validé par la séquence croissante** (supérieur au
  dernier numéro accepté, écart borné). Un en-tête hors séquence est du bruit (folio, liste de
  copies) et n'ouvre pas de notice ; un numéro sauté est consigné (`missing_numbers`) ;
- **resynchronisation** : un numéro hors fenêtre (trou long, pages inversées) n'est accepté que si
  les candidats suivants prolongent la séquence à partir de lui (`RESYNC_*`) et qu'il n'a jamais été
  accepté ; la notice reprise est suspecte (numéro non exporté, liens `unresolved`), ainsi que la
  précédente en cas de retour en arrière ;
- une notice qui reçoit bien plus de passages que la médiane du volume (`abnormal_limit`) a sans
  doute absorbé une table ou des pages sans en-tête : ses liens sont `unresolved` ;
- une notice **suivie d'un trou** de numérotation peut avoir absorbé le texte de la notice perdue :
  ses liens sont `unresolved` (ADR 0003, décision 4), non proposés ;
- **pages à colonnes** (en-têtes côte à côte, lus sur les coordonnées) : chaque bloc va à l'en-tête
  qui le précède **dans sa colonne** (un en-tête centré ferme les colonnes), et les notices sont
  lues par rangées ou par colonnes, selon le sens où leurs numéros croissent (`column_order`). Un
  texte à cheval sur les deux colonnes, ou en haut de la page qui suit deux colonnes, n'a pas de
  propriétaire sûr : les notices concernées sont `column_layout_ambiguous` (liens `unresolved`) ;
  le bloc à cheval n'est rattaché à aucune ;
- les blocs de la notice deviennent des passages : états, commentaires (liés à l'estampe de la
  notice), en-tête et ventes (conservés, non liés) ; texte exact de l'OCR, aucune correction.

Résolution E0 (estampes), seulement si la config nomme un référentiel :
`referentials.resolve_print`, clé = (catalogue, artiste, numéro) ; l'état n'est pas dans la clé.
Un seul objet AIC : `resolved`. Plusieurs objets (épreuves ou états d'une même estampe) :
`ambiguous`, tous gardés dans `external_ids`, aucun choisi, aucune image affichée. Aucun objet :
`unresolved`. Image seulement si la fiche AIC est `is_public_domain` avec `image_id`
(conditions : docs/sources/rights/delteil-meryon-aic.md).
"""

# ruff: noqa: RUF001
from __future__ import annotations

import itertools
import json
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml

from lesternowak import export
from lesternowak.alto import AltoPage, Block, union
from lesternowak.ia_djvu import (
    IA_BASE,
    IAClient,
    _sha,
    _sheet,
    parse_djvu,
    text_rights,
)
from lesternowak.models import (
    ArtworkRef,
    Decision,
    Evidence,
    Link,
    LinkStatus,
    PageRef,
    PassageFunction,
    Resolution,
    RightsDecision,
    Run,
    SourceAsset,
    Span,
)
from lesternowak.referentials import ReferenceArtwork, resolve_print

AIC_TERMS = "https://www.artic.edu/terms"
IMAGE_ACTIONS = (
    "display_pilot",
    "publish_image",
    "redistribute_image",
    "tdm",
    "remote_llm",
    "training",
)
LINKED_KINDS = ("state", "commentary")

# resynchronisation : le candidat hors fenêtre doit être suivi, parmi les RESYNC_LOOKAHEAD
# candidats suivants, d'au moins RESYNC_FOLLOWERS numéros inédits qui le prolongent pas à pas
RESYNC_LOOKAHEAD = 8
RESYNC_FOLLOWERS = 2
RESYNC_STEP = 3
# ... et, pour un saut en avant, aucun des RESYNC_GUARD candidats suivants ne reprend la séquence
# courante (sinon : numéros mal lus en série, ex. 3 lu 8, et non un saut)
RESYNC_GUARD = 3
RESYNC_MAX_JUMP = 100  # au-delà : une année, un prix ou un renvoi, pas un numéro de notice

# pages à colonnes (fractions de la page)
SAME_HEADER_ROW = 0.03  # deux en-têtes à la même hauteur
HEADER_BITE = 0.01  # un bloc peut commencer un peu au-dessus du bas de la ligne d'en-tête
CENTERED_HEADER = 0.03  # débord de chaque côté de la gouttière : en-tête sur toute la largeur
SPANNING_BLOCK = 0.08  # ... et d'un bloc de texte à cheval sur les deux colonnes


# --- configuration -----------------------------------------------------------------------------


@dataclass
class NumberedConfig:
    id: str
    identifier: str
    type: str
    language: str
    rights_sheet: str
    rights_id: str
    referential: str | None
    first_page: int
    last_page: int
    catalogue: str  # « Delteil »
    artist_token: str  # « Meryon »
    artist_heading: str  # intitulé imprimé (page de titre)
    header_inline: re.Pattern
    header_number_only: re.Pattern
    section_break: re.Pattern
    state_start: re.Pattern
    sales_start: re.Pattern
    header_line: re.Pattern
    max_gap: int = 6
    first_number: int = 1  # numéro attendu de la première notice (borne la séquence)
    last_number: int = 0  # dernier numéro annoncé par le volume (0 : inconnu)
    min_chars: int = 25
    min_letter_share: float = 0.55
    # notice anormale : plus de max(plancher, facteur x médiane du volume). Les planchers sont
    # au-dessus des maxima observés sur des notices saines (32 passages, Corot ; 6 images d'états,
    # Meryon n° 34) : la règle ne vise que les absorptions massives.
    passage_floor: int = 40
    passage_factor: float = 6.0
    image_floor: int = 6
    image_factor: float = 4.0
    min_plausible_share: float = 0.55  # part de jetons plausibles (voir `token_plausibility`)
    max_symbol_share: float = 0.04  # part de symboles d'OCR parasite (^ * ■ © | ~ ...)
    short_block: int = 40
    raw: dict = field(default_factory=dict)


def load_numbered_config(path: Path) -> NumberedConfig:
    d = yaml.safe_load(path.read_text("utf-8"))
    if d.get("source") != "internet_archive" or d.get("route") != "ia_djvu_numbered":
        raise ValueError(f"{path} : seule la voie ia_djvu_numbered est gérée ici")
    sg, ent = d["segmentation"], d["entries"]
    pg = d.get("pages") or {}
    rx = lambda k: re.compile(sg[k])  # noqa: E731
    for k in ("header_inline", "header_number_only"):
        if "num" not in rx(k).groupindex:
            raise ValueError(f"{path} : segmentation.{k} doit définir le groupe « num »")
    return NumberedConfig(
        id=d["id"],
        identifier=d["identifier"],
        type=d["type"],
        language=d.get("language", ""),
        rights_sheet=d["rights_sheet"],
        rights_id=d.get("rights_id", d["id"]),
        referential=d.get("referential"),
        first_page=int(pg.get("first", 1)),
        last_page=int(pg.get("last", 10**6)),
        catalogue=ent["catalogue"],
        artist_token=ent["artist_token"],
        artist_heading=ent.get("artist_heading", ""),
        header_inline=rx("header_inline"),
        header_number_only=rx("header_number_only"),
        section_break=rx("section_break"),
        state_start=rx("state_start"),
        sales_start=rx("sales_start"),
        header_line=rx("header_line"),
        max_gap=int(sg.get("max_gap", 6)),
        first_number=int(sg.get("first_number", 1)),
        last_number=int(sg.get("last_number", 0)),
        min_chars=int(sg.get("min_chars", 25)),
        min_letter_share=float(sg.get("min_letter_share", 0.55)),
        min_plausible_share=float(sg.get("min_plausible_share", 0.55)),
        max_symbol_share=float(sg.get("max_symbol_share", 0.04)),
        short_block=int(sg.get("short_block", 40)),
        passage_floor=int(sg.get("passage_floor", 40)),
        passage_factor=float(sg.get("passage_factor", 6.0)),
        image_floor=int(sg.get("image_floor", 6)),
        image_factor=float(sg.get("image_factor", 4.0)),
        raw=d,
    )


# --- segmentation ------------------------------------------------------------------------------


@dataclass
class Entry:
    ordinal: int
    number: int
    number_end: int  # = number, sauf notice double (« 88-89. — ... »)
    suffix: str
    label: str  # numéro tel qu'imprimé : « 31 », « 17-A »
    page: int
    block: int
    num_span: tuple[int, int]  # offsets de page du numéro
    title_page: int
    title_span: tuple[int, int]  # offsets de page du titre (première ligne)
    title: str
    body: list[tuple[int, int, Block]] = field(default_factory=list)  # page, bloc, bloc
    followed_by_gap: bool = False
    rejected_after: bool = False  # un en-tête hors séquence suit : numéro suspect
    duplicate: bool = False  # numéro lu deux fois de suite : lequel est vrai est indécidable
    resync: bool = False  # zone de reprise de la séquence (saut ou retour en arrière)
    column_ambiguous: bool = False  # un texte voisin a pu être le sien ou celui d'à côté

    @property
    def suspect(self) -> bool:
        return self.rejected_after or self.duplicate or self.resync


def _upper_share(s: str, n: int = 8) -> float:
    letters = [c for c in s if c.isalpha()][:n]
    return sum(c.isupper() for c in letters) / len(letters) if letters else 0.0


def _is_title(s: str) -> bool:
    return len([c for c in s if c.isalpha()]) >= 4 and _upper_share(s) >= 0.7


def _detect(cfg: NumberedConfig, blocks: list[Block], bi: int) -> dict | None:
    """Entrée candidate ouverte par le bloc `bi` d'une page (numéro non encore validé)."""
    blk = blocks[bi]
    ln = blk.lines[0]
    m = cfg.header_inline.match(ln.text)
    if m and _is_title(m["title"]):
        sfx = m["sfx"] or ""
        return {
            "number": int(m["num"]),
            "number_end": int(m["num2"] or m["num"]),
            "suffix": sfx,
            "num": (ln.start + m.start("num"), ln.start + m.end("num2" if m["num2"] else "num")),
            "title": m["title"],
            "title_span": (ln.start + m.start("title"), ln.start + m.end("title")),
            "skip_first": 1,
        }
    m = cfg.header_number_only.match(ln.text)
    if m and len(blk.lines) == 1 and bi + 1 < len(blocks):
        nxt = blocks[bi + 1].lines[0]
        t = re.sub(r"^[\s—–\-~^¥'_=]+", "", nxt.text)
        if _is_title(t):
            off = len(nxt.text) - len(t)
            return {
                "number": int(m["num"]),
                "number_end": int(m["num"]),
                "suffix": m.groupdict().get("sfx") or "",
                "num": (ln.start + m.start("num"), ln.start + m.end("num")),
                "title": t,
                "title_span": (nxt.start + off, nxt.end),
                "skip_first": 1,
                "title_in_next_block": True,
            }
    return None


def _resyncs(
    cfg: NumberedConfig, cand: dict, following: list[dict], last: int, used: set[int]
) -> bool:
    """Le candidat hors fenêtre ouvre-t-il une séquence confirmée par les candidats suivants ?"""
    n = cand["number"]
    top = cfg.last_number or float("inf")  # 0 : inconnu
    if cand["suffix"] or not cfg.first_number <= n <= top or abs(n - last) > RESYNC_MAX_JUMP:
        return False
    if used.intersection(range(n, cand["number_end"] + 1)):
        return False  # jamais de doublon
    if (
        n > last
        and any(  # saut en avant seulement : un retour en arrière reprend sous « last »
            last < c["number"] <= last + cfg.max_gap and c["number"] not in used
            for c in following[:RESYNC_GUARD]
        )
    ):
        return False
    prev, found = cand["number_end"], 0
    for c in following[:RESYNC_LOOKAHEAD]:
        m = c["number"]
        if not c["suffix"] and m not in used and prev < m <= min(prev + RESYNC_STEP, top):
            prev, found = c["number_end"], found + 1
    return found >= RESYNC_FOLLOWERS


def _chars(blk: Block) -> int:
    return sum(len(x.text) for x in blk.lines)


def _states_text(cfg: NumberedConfig, blk: Block) -> bool:
    return _chars(blk) >= cfg.min_chars and any(
        cfg.state_start.match(x.text.strip()) for x in blk.lines
    )


def _lone_column_heads(
    cfg: NumberedConfig, blocks: list[Block], heads: dict[int, dict | None]
) -> list[int]:
    """Un seul en-tête lu dans une colonne alors que des états sont imprimés côte à côte : l'en-tête
    voisin a sans doute échappé à l'OCR, et son texte irait à la notice lue."""
    states = [b.bbox for i, b in enumerate(blocks) if i not in heads and _states_text(cfg, b)]
    gutters = [
        (a[2] + b[0]) / 2
        for a, b in itertools.permutations(states, 2)
        if a[2] <= b[0] and min(a[3], b[3]) > max(a[1], b[1])
    ]
    if not gutters:
        return []
    g = statistics.median(gutters)
    return [
        i
        for i, c in heads.items()
        if c and (blocks[i].lines[0].bbox[2] < g or blocks[i].lines[0].bbox[0] > g)
    ]


@dataclass
class PageOrder:
    """Ordre de lecture des blocs d'une page."""

    order: list[int]  # indices de blocs
    ambiguous: list[int] = field(default_factory=list)  # en-têtes dont le texte est incertain
    top: list[int] = field(default_factory=list)  # blocs placés avant tout en-tête
    open_columns: list[int] = field(default_factory=list)  # derniers en-têtes des deux colonnes


def column_order(
    cfg: NumberedConfig, blocks: list[Block], heads: dict[int, dict | None]
) -> PageOrder:
    """`heads` : bloc -> notice candidate (None : intertitre de section). Sans deux en-têtes côte à
    côte, l'ordre de l'OCR est gardé tel quel."""
    box = {i: blocks[i].lines[0].bbox for i in heads}
    pairs = [
        (i, j) if box[i][0] < box[j][0] else (j, i)
        for i, j in itertools.combinations(heads, 2)
        if abs(box[i][1] - box[j][1]) < SAME_HEADER_ROW
        and (box[i][2] <= box[j][0] or box[j][2] <= box[i][0])
    ]
    first = min(heads, default=len(blocks))
    if not pairs:
        return PageOrder(
            list(range(len(blocks))), _lone_column_heads(cfg, blocks, heads), list(range(first))
        )
    gutter = statistics.median((box[i][2] + box[j][0]) / 2 for i, j in pairs)
    paired = {i for p in pairs for i in p}

    def column(i: int) -> int | None:
        x0, _, x1, _ = box[i]
        if i not in paired and x0 < gutter - CENTERED_HEADER and x1 > gutter + CENTERED_HEADER:
            return None
        return int((x0 + x1) / 2 >= gutter)

    cols = {i: column(i) for i in heads}
    title = {i + 1 for i, c in heads.items() if c and c.get("title_in_next_block")}
    owned: dict[int, list[int]] = {i: [] for i in heads}
    top: list[int] = []
    ambiguous: set[int] = set()

    def latest(above: list[int]) -> int:
        return max(above, key=lambda i: box[i][1])

    for bi, blk in enumerate(blocks):
        if bi in heads or bi in title:
            continue
        x0, y0, x1, _ = blk.bbox
        above = [i for i in heads if box[i][1] <= y0 + HEADER_BITE]
        spanning = x0 < gutter - SPANNING_BLOCK and x1 > gutter + SPANNING_BLOCK
        if not spanning:
            side = int((x0 + x1) / 2 >= gutter)
            above = [i for i in above if cols[i] in (side, None)]
        if not above:
            top.append(bi)
        elif spanning and cols[latest(above)] is not None:
            # texte à cheval sous deux notices côte à côte : rattaché à aucune ; si ce sont des
            # états (lignes des deux colonnes fondues par l'OCR), les deux notices sont incertaines
            if _states_text(cfg, blk):
                for c in (0, 1):
                    if col := [i for i in above if cols[i] == c]:
                        ambiguous.add(latest(col))
        else:
            owned[latest(above)].append(bi)

    # une seule des deux notices côte à côte a un texte : il est peut-être commun aux deux
    def has_text(i: int) -> bool:
        return any(
            _chars(blocks[b]) >= cfg.min_chars
            and not cfg.header_line.search(blocks[b].lines[0].text)
            for b in owned[i]
        )

    for i, j in pairs:
        if heads[i] and heads[j] and has_text(i) != has_text(j):
            ambiguous |= {i, j}

    # rangées (haut -> bas, gauche -> droite) ou colonnes, entre deux en-têtes pleine largeur
    by_y = sorted(heads, key=lambda i: box[i][1])
    rows: list[list[int]] = []
    for i in by_y:
        if rows and box[i][1] - box[rows[-1][0]][1] < SAME_HEADER_ROW:
            rows[-1].append(i)
        else:
            rows.append([i])
    by_rows = [i for r in rows for i in sorted(r, key=lambda i: box[i][0])]
    bands: list[list[int]] = [[]]
    for i in by_y:
        if cols[i] is None:
            bands += [[i], []]
        else:
            bands[-1].append(i)
    by_cols = [i for b in bands for i in sorted(b, key=lambda i: (cols[i] or 0, box[i][1]))]

    def increasing(seq: list[int]) -> bool:
        nums = [heads[i]["number"] for i in seq if heads[i]]
        return all(a <= b for a, b in itertools.pairwise(nums))

    ordered = next((s for s in (by_rows, by_cols) if increasing(s)), sorted(heads))
    order = list(top)
    for i in ordered:
        order.append(i)
        if i + 1 in title and heads[i] and heads[i].get("title_in_next_block"):
            order.append(i + 1)
        order += owned[i]
    last_band = next((b for b in reversed(bands) if b), [])
    tail: list[int] = []
    if last_band and cols[by_y[-1]] is not None:
        for c in (0, 1):
            if col := [i for i in last_band if cols[i] == c]:
                tail.append(latest(col))
    return PageOrder(order, sorted(ambiguous), top, tail if len(tail) == 2 else [])


def segment_numbered(pages: list[AltoPage], cfg: NumberedConfig) -> tuple[list[Entry], list[dict]]:
    """Notices validées par la séquence + candidats refusés (bruit)."""
    entries: list[Entry] = []
    rejected: list[dict] = []
    seen: set[tuple[int, str]] = set()
    used: set[int] = set()  # numéros déjà acceptés
    # tous les en-têtes de forme valable, dans l'ordre du volume (confirmation des reprises)
    shaped: dict[tuple[int, int], dict] = {}
    layouts: dict[int, PageOrder] = {}
    for pi in range(cfg.first_page - 1, min(cfg.last_page, len(pages))):
        blocks = pages[pi].blocks
        heads: dict[int, dict | None] = {}
        for bi, blk in enumerate(blocks):
            if cfg.section_break.search(blk.lines[0].text):
                heads[bi] = None
            elif (c := _detect(cfg, blocks, bi)) is not None:
                heads[bi] = c
        layouts[pi] = column_order(cfg, blocks, heads)
        for bi in layouts[pi].order:
            if c := heads.get(bi):
                shaped[pi, bi] = c
    ordered = list(shaped.values())
    rank = {k: i for i, k in enumerate(shaped)}
    cur: Entry | None = None
    between = False
    at_head: dict[tuple[int, int], Entry] = {}
    open_columns: list[Entry] = []  # page précédente finie sur deux notices côte à côte
    for pi in range(cfg.first_page - 1, min(cfg.last_page, len(pages))):
        blocks = pages[pi].blocks
        skip_next_block = False
        layout = layouts[pi]
        if open_columns and any(_states_text(cfg, blocks[i]) for i in layout.top):
            # suite de l'une ou l'autre colonne : indécidable
            for e in open_columns:
                e.column_ambiguous = True
        for bi in layout.order:
            blk = blocks[bi]
            if skip_next_block:
                skip_next_block = False
                continue
            head = blk.lines[0].text
            if cfg.section_break.search(head):
                cur, between = None, True
                continue
            cand = shaped.get((pi, bi))
            if cand is not None:
                n, sfx = cand["number"], cand["suffix"]
                last = entries[-1].number_end if entries else cfg.first_number - 1
                # « 17-A » : après la notice 17 ; sinon strictement croissant, écart borné
                ok = last <= n <= last + cfg.max_gap if sfx else last < n <= last + cfg.max_gap
                # numéro identique à celui de la notice précédente (« 63 » lu deux fois) : l'OCR a
                # mal lu l'un des deux (ex. la 62 lue « 63 »). Aucun des deux n'est affirmé : les
                # deux notices sont ouvertes et marquées suspectes (numéro non exporté, liens
                # `unresolved`), au lieu de garder la première et de jeter la seconde.
                dup = bool(entries) and not sfx and not entries[-1].suffix and n == last
                numbers = set(range(n, cand["number_end"] + 1))
                fresh = (n, sfx) not in seen and (bool(sfx) or not used & numbers)
                # hors fenêtre : trou long ou pages dans le désordre, confirmés par la suite
                resync = (
                    not ok
                    and not dup
                    and _resyncs(cfg, cand, ordered[rank[pi, bi] + 1 :], last, used)
                )
                if (ok and fresh) or dup or resync:
                    seen.add((n, sfx))
                    used |= numbers
                    tp = pi
                    n2 = cand["number_end"]
                    cur = Entry(
                        len(entries) + 1,
                        n,
                        n2,
                        sfx,
                        f"{n}-{n2}" if n2 != n else (f"{n}-{sfx}" if sfx else str(n)),
                        pi,
                        bi,
                        cand["num"],
                        tp,
                        cand["title_span"],
                        cand["title"],
                    )
                    if resync:
                        cur.resync = True
                        if entries and n < last:  # retour en arrière : les deux côtés
                            entries[-1].resync = True
                        rejected.append(
                            {"view": pi + 1, "text": head[:80], "number": n, "resync": True}
                        )
                    if dup:
                        cur.duplicate = True
                        entries[-1].duplicate = True
                        rejected.append(
                            {"view": pi + 1, "text": head[:80], "number": n, "duplicate": True}
                        )
                    entries.append(cur)
                    at_head[pi, bi] = cur
                    between = False
                    skip_next_block = bool(cand.get("title_in_next_block"))
                    if len(blk.lines) > 1 and not skip_next_block:
                        rest = Block(blk.id, union([x.bbox for x in blk.lines[1:]]), blk.lines[1:])
                        rest.start, rest.end = blk.lines[1].start, blk.end
                        cur.body.append((pi, bi, rest))
                    continue
                # en-tête de forme valable mais hors séquence (numéro dupliqué ou mal lu) : la
                # notice courante se termine là et son numéro devient suspect ; le texte suivant
                # n'est rattaché à aucune notice jusqu'à la prochaine entrée validée
                rejected.append({"view": pi + 1, "text": head[:80], "number": n})
                if cur is not None:
                    cur.rejected_after = True
                cur, between = None, True
                continue
            if cur is not None and not between:
                cur.body.append((pi, bi, blk))
        for i in layout.ambiguous:
            if (e := at_head.get((pi, i))) is not None:
                e.column_ambiguous = True
        if any((pi, i) in shaped for i in range(len(blocks))):
            open_columns = [at_head[pi, i] for i in layout.open_columns if (pi, i) in at_head]
    for a, b in itertools.pairwise(entries):
        # trou : un numéro intermédiaire n'est porté par aucune notice du volume
        a.followed_by_gap = any(n not in used for n in range(a.number_end + 1, b.number))
    return entries, rejected


def local_artwork_id(cfg: NumberedConfig, e: Entry) -> tuple[str, str]:
    """(identifiant d'œuvre, identifiant local lisible). Notice suspecte : le rang évite de fondre
    deux notices portant le même numéro lu."""
    local_id = f"{cfg.id}#{e.label}" + (f"?{e.ordinal}" if e.suspect else "")
    return "loc_" + _sha(local_id)[:12], local_id


def suspect_numbers(entries: list[Entry]) -> list[int]:
    """Numéros imprimés portés par une notice suspecte (doublon ou en-tête hors séquence)."""
    return sorted({n for e in entries if e.suspect for n in range(e.number, e.number_end + 1)})


def missing_numbers(entries: list[Entry]) -> list[int]:
    got = {n for e in entries for n in range(e.number, e.number_end + 1)}
    return [n for n in range(min(got), max(got) + 1) if n not in got]


def abnormal_limit(counts: list[int], floor: int, factor: float) -> float:
    """Au-delà de ce nombre, une notice reçoit anormalement plus que la médiane du volume."""
    return max(floor, factor * statistics.median(counts)) if counts else float(floor)


def classify_blocks(cfg: NumberedConfig, text: str, leading: bool) -> str:
    """header | state | sales | commentary (heuristique de structure, jamais un jugement)."""
    t = text.strip()
    if cfg.sales_start.match(t):
        return "sales"
    if cfg.state_start.match(t):
        return "state"
    if leading and (len(t) <= cfg.short_block or cfg.header_line.search(t)):
        return "header"
    return "commentary"


def letter_share(s: str) -> float:
    chars = [c for c in s if not c.isspace()]
    return sum(c.isalpha() for c in chars) / len(chars) if chars else 0.0


_VOWELS = set("aeiouyàâäéèêëîïôöùûüœæ")
_WORD = re.compile(r"[a-zà-ÿœæ]+(?:['’-][a-zà-ÿœæ]+)*", re.I)
_NUMERIC = re.compile(r"\d+[a-z°]{0,3}\.?|[IVXLC]+[eE]?|[ivxlc]+", re.I)
_SYMBOLS = set("^*■<>©|\\&~=@£¥§{}")


def token_plausibility(s: str) -> float:
    """Part des jetons qui ressemblent à un mot ou à un nombre (heuristique, sans dictionnaire) :
    lettres seules (apostrophes et traits d'union internes admis), au moins une voyelle, pas de
    suite de 5 consonnes, pas de majuscule au milieu d'un mot ; nombres et chiffres romains admis.
    Mesure la lisibilité de l'OCR, jamais le sens."""
    good = n = 0
    for tok in s.split():
        core = tok.strip(".,;:!?()[]«»\"'’—–-_*")
        if not core:
            continue
        n += 1
        if _NUMERIC.fullmatch(core):
            good += 1
            continue
        if not _WORD.fullmatch(core):
            continue
        w = re.sub(r"['’-]", "", core)
        if len(w) >= 2 and not any(c in _VOWELS for c in w.lower()):
            continue
        if re.search(r"[^aeiouyà-ÿœæ]{5,}", w, re.I) or re.search(r"[a-zà-ÿ][A-ZÀ-Þ]", w):
            continue
        good += 1
    return good / n if n else 0.0


def symbol_share(s: str) -> float:
    chars = [c for c in s if not c.isspace()]
    return sum(c in _SYMBOLS for c in chars) / len(chars) if chars else 0.0


def text_quality(cfg: NumberedConfig, s: str) -> str | None:
    """Drapeau de lisibilité OCR (le passage est gardé tel quel, mais jamais lié) ou None."""
    if letter_share(s) < cfg.min_letter_share:
        return "low_letter_share"
    if token_plausibility(s) < cfg.min_plausible_share:
        return "implausible_tokens"
    if symbol_share(s) > cfg.max_symbol_share:
        return "symbol_noise"
    return None


# --- droits d'image (AIC) ----------------------------------------------------------------------


def aic_image_rights(
    ref: ReferenceArtwork | None, at: datetime, why: str = ""
) -> list[RightsDecision]:
    """`allow` seulement si la fiche AIC est domaine public avec image (conditions AIC : CC0 pour
    le drapeau domaine public) ; sinon `unknown` pour chaque action, jamais `allow` par défaut."""
    ok = bool(ref and ref.is_public_domain and ref.image_url)
    basis = (
        "fiche AIC is_public_domain=true avec image_id : image CC0 selon les conditions AIC "
        "(artic.edu/terms)"
        if ok
        else why or "pas de fiche AIC unique avec image domaine public : droits image non établis"
    )
    return [
        RightsDecision(
            asset="images",
            action=a,
            decision=Decision.allow if ok else Decision.unknown,
            basis=basis,
            evidence_url=AIC_TERMS,
            checked_at=at,
        )
        for a in IMAGE_ACTIONS
    ]


# --- assemblage --------------------------------------------------------------------------------


def build_numbered_volume(
    cfg: NumberedConfig,
    client: IAClient,
    out: Path,
    root: Path = Path("."),
    refs: list[ReferenceArtwork] | None = None,
    pages: list[AltoPage] | None = None,
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    meta_f = client.metadata(cfg.identifier)
    djvu = client.djvu(cfg.identifier)
    assert djvu.body is not None and meta_f.body is not None
    ia_meta = json.loads(meta_f.body).get("metadata", {})
    pages = pages if pages is not None else parse_djvu(djvu.body)
    entries, rejected = segment_numbered(pages, cfg)
    sheet = _sheet(cfg, root)  # type: ignore[arg-type]
    rights_text = text_rights(cfg, sheet, ia_meta, t0)  # type: ignore[arg-type]
    run = Run(
        id="run_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "source": "internet_archive",
            "route": "ia_djvu_numbered",
            "identifier": cfg.identifier,
            "djvu_sha256": djvu.sha256,
            "rule": "E1 notice_structure (numéro validé par séquence croissante)",
            "text_fidelity": "ocr_raw",
            "referential": cfg.referential,
            "print_catalogue": cfg.catalogue,
            "artist_token": cfg.artist_token,
        },
        started_at=t0,
    )
    used = sorted(
        {e.page for e in entries}
        | {e.title_page for e in entries}
        | {pi for e in entries for pi, _, _ in e.body}
    )
    assets: dict[int, SourceAsset] = {}
    for pi in used:
        txt = pages[pi].text
        assets[pi] = SourceAsset(
            id="ia_" + _sha(f"{cfg.identifier}|{pi + 1}|{txt}")[:12],
            url=f"{IA_BASE}/details/{cfg.identifier}/page/n{pi}/mode/1up",
            sha256=_sha(txt),
            captured_at=datetime.fromisoformat(djvu.captured_at),
            media_type="text/plain; charset=utf-8; source=djvu.xml (texte canonique de la page)",
            local_path=str(djvu.path),
        )
    aid = {pi: a.id for pi, a in assets.items()}

    spans: dict[str, Span] = {}
    artworks: list[ArtworkRef] = []
    links: list[Link] = []
    resolutions: list[dict] = []
    kinds: Counter[str] = Counter()
    res_status: Counter[str] = Counter()
    notice_links: dict[str, list[tuple[Span, str]]] = {}
    for e in entries:
        # notice suspecte : le numéro lu n'est affirmé ni comme numéro de catalogue ni comme clé
        a_id, local_id = local_artwork_id(cfg, e)
        ln_txt = pages[e.page].text
        attrs = [
            {
                "kind": "catalogue_number_unreliable" if e.suspect else "catalogue_number",
                "asset_id": aid[e.page],
                "char_start": e.num_span[0],
                "char_end": e.num_span[1],
                "text": ln_txt[e.num_span[0] : e.num_span[1]],
                "value": (
                    {
                        "catalogue": cfg.catalogue,
                        "number": None,
                        "read_as": e.number,
                        "reliable": False,
                    }
                    if e.suspect
                    else {"catalogue": cfg.catalogue, "number": e.number, "suffix": e.suffix}
                ),
            },
            {
                "kind": "title",
                "asset_id": aid[e.title_page],
                "char_start": e.title_span[0],
                "char_end": e.title_span[1],
                "text": pages[e.title_page].text[e.title_span[0] : e.title_span[1]],
                "value": e.title,
            },
        ]
        art = ArtworkRef(
            id=a_id,
            catalogue_number="" if e.suspect else e.label,
            artwork_local_id=local_id,
            local_label=f"({e.label}?) — {e.title}" if e.suspect else f"{e.label}. — {e.title}",
            artist_heading=cfg.artist_heading or None,
            title=e.title,
            local_attributes=attrs,
            flags=(["followed_by_numbering_gap"] if e.followed_by_gap else [])
            + (["numbering_suspect"] if e.suspect else [])
            + (["duplicate_number"] if e.duplicate else [])
            + (["catalogue_number_not_asserted"] if e.suspect else [])
            + (["column_layout_ambiguous"] if e.column_ambiguous else []),
        )
        # résolution E0 : seulement pour un numéro simple, sans suffixe ni suspicion
        cand_refs: list[ReferenceArtwork] = []
        if refs is None or not cfg.referential:
            art.resolution = Resolution(
                status="unresolved", reason="[sans référentiel] aucun référentiel chargé"
            )
        elif e.suffix or e.number_end != e.number:
            # « 17-A », « 88-89 » : jamais résolues automatiquement (la clé numérique perdrait la
            # forme imprimée : « 88-89 » -> « 8889 », « 17-A » -> « 17A »)
            art.resolution = Resolution(
                status="unresolved",
                reason="[notice double ou suffixée] « "
                + e.label
                + " » n'est pas résolue automatiquement (clé E0 numérique non applicable)",
            )
        elif e.suspect:
            why = (
                "numéro lu deux fois de suite (l'un des deux est mal lu)"
                if e.duplicate
                else "un en-tête hors séquence suit cette notice"
            )
            art.resolution = Resolution(
                status="unresolved",
                reason=f"[numérotation suspecte] {why} ; le numéro n'est pas utilisé pour la "
                "résolution",
            )
        else:
            r = resolve_print(cfg.catalogue, cfg.artist_token, e.label, refs)
            by_id = {x.ref_id: x for x in refs}
            cand_refs = [by_id[c] for c in r["candidates"]]
            art.resolution = Resolution(
                status=r["status"],
                mechanism="E0" if r["status"] != "unresolved" else None,
                signals=[
                    {"ref_id": c, "catalogue": cfg.catalogue, "number": e.label, "states": s}
                    for c, s in r["states"].items()
                ],
                candidates=r["candidates"],
                reason=r["reason"],
            )
            art.external_ids = [
                {
                    "scheme": "aic",
                    "ref_id": x.ref_id,
                    "states": r["states"][x.ref_id],
                    "collection_url": x.collection_url,
                    "is_public_domain": x.is_public_domain,
                }
                for x in cand_refs
            ]
        res_status[art.resolution.status] += 1
        unique = art.resolution.status == "resolved"
        ref = cand_refs[0] if unique else None
        resolutions.append(
            {
                "artwork_id": a_id,
                "status": art.resolution.status,
                "mechanism": art.resolution.mechanism,
                "candidates": art.resolution.candidates,
                "ref_id": ref.ref_id if ref else None,
                "title": ref.title if ref else None,
                "artist": ref.artist if ref else None,
                "collection_url": ref.collection_url if ref else None,
                "image_url": ref.image_url if ref else "",
                "image_license": ref.image_license if ref else "unknown",
                "is_public_domain": ref.is_public_domain if ref else False,
                "states": art.resolution.signals,
                "catalogue_display": ref.catalogue_display if ref else None,
                "candidate_urls": [x.collection_url for x in cand_refs],
            }
        )
        artworks.append(art)

        # passages : un par bloc de la notice (l'en-tête « N. — TITRE » est dans l'attribut title)
        out_list: list[tuple[Span, str]] = []
        leading = True
        para = 0
        for pi, _, blk in e.body:
            txt = pages[pi].text[blk.start : blk.end]
            if len(txt.strip()) < cfg.min_chars:
                continue
            kind = classify_blocks(cfg, txt, leading)
            if kind != "header":
                leading = False
            qflag = text_quality(cfg, txt)
            low = qflag is not None
            sid = "spn_" + _sha(f"{aid[pi]}|{blk.start}|{blk.end}|{txt}")[:12]
            spans[sid] = Span(
                id=sid,
                asset_id=aid[pi],
                section_label=f"notice {e.label} · {kind}",
                paragraph_index=para,
                char_start=blk.start,
                char_end=blk.end,
                text=txt,
                text_fidelity="ocr_raw",
                quality_flag=qflag,
                page_refs=[
                    PageRef(
                        view=pi + 1,
                        page_label=None,
                        bbox=blk.bbox,
                        source_bbox=union([ln.src_bbox for ln in blk.lines]),
                        source_coordinate_system=(
                            f"djvu_xml:pixel:{pages[pi].width:g}x{pages[pi].height:g}"
                        ),
                    )
                ],
            )
            para += 1
            kinds[kind] += 1
            if kind in LINKED_KINDS and not low:
                out_list.append((spans[sid], kind))
        notice_links[a_id] = out_list

    counts = [len(v) for v in notice_links.values() if v]
    limit = abnormal_limit(counts, cfg.passage_floor, cfg.passage_factor)
    abnormal = {a for a, v in notice_links.items() if len(v) > limit}
    res_by_art = {r["artwork_id"]: r for r in resolutions}
    ref_by_id = {r.ref_id: r for r in refs or []}
    for art in artworks:
        r = res_by_art[art.id]
        rights = list(rights_text)
        if r["status"] == "resolved":
            rights += aic_image_rights(ref_by_id[r["ref_id"]], t0)
        elif r["status"] == "ambiguous":
            rights += aic_image_rights(
                None, t0, "plusieurs objets AIC pour ce numéro : aucun choisi, aucune image"
            )
        else:
            rights += aic_image_rights(None, t0)
        columns = "column_layout_ambiguous" in art.flags
        gap = any(f != "column_layout_ambiguous" for f in art.flags)
        heavy = art.id in abnormal
        if heavy:
            art.flags.append("abnormal_passage_count")
        for sp, kind in notice_links[art.id]:
            expl = (
                f"E1 : passage ({kind}) de la notice « {art.local_label} » (numéro "
                f"{cfg.catalogue} lu, séquence croissante), rattaché par la structure de "
                "notice ; non validé."
            )
            if gap:
                expl += (
                    " Numérotation trouée ou suspecte juste après cette notice : le passage a pu "
                    "appartenir à une notice dont l'en-tête n'a pas été lu ; lien non proposé."
                )
            if columns:
                expl += (
                    " Page à deux colonnes : un texte voisin peut appartenir à cette notice ou à "
                    "celle d'à côté ; lien non proposé."
                )
            if heavy:
                expl += (
                    f" La notice reçoit {len(notice_links[art.id])} passages, au-delà de "
                    f"{limit:g} (médiane du volume) : table ou pages sans en-tête probablement "
                    "absorbées ; lien non proposé."
                )
            links.append(
                Link(
                    id="lnk_" + _sha(f"{art.id}|{sp.id}|notice_structure")[:12],
                    artwork_id=art.id,
                    span_id=sp.id,
                    role=PassageFunction.unclassified,
                    evidence=[
                        Evidence(
                            mechanism="notice_structure",
                            quoted_heading=art.local_label or "",
                            explanation=expl,
                        )
                    ],
                    status=LinkStatus.unresolved
                    if gap or columns or heavy
                    else LinkStatus.machine_proposed,
                    rights=rights,
                    run_id=run.id,
                )
            )
    for sp in spans.values():
        pg = next(p for p, a in assets.items() if a.id == sp.asset_id)
        assert pages[pg].text[sp.char_start : sp.char_end] == sp.text, sp.id
    for a in artworks:
        for at in a.local_attributes:
            pg = next(p for p, x in assets.items() if x.id == at["asset_id"])
            assert pages[pg].text[at["char_start"] : at["char_end"]] == at["text"], at

    out.mkdir(parents=True, exist_ok=True)
    export.write_jsonl(out / "artworks.jsonl", artworks)
    export.write_jsonl(out / "spans.jsonl", list(spans.values()))
    export.write_jsonl(out / "links.jsonl", links)
    export.write_jsonl(out / "assets.jsonl", list(assets.values()))
    export.write_jsonl(out / "runs.jsonl", [run])
    export.write_jsonl(out / "rights.jsonl", rights_text)
    (out / "resolutions.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in resolutions), "utf-8"
    )
    miss = missing_numbers(entries) if entries else []
    n_img = sum(
        1
        for r in resolutions
        if r["status"] == "resolved" and r["image_url"] and r["is_public_domain"]
    )
    report = {
        "catalogue": cfg.id,
        "identifier": cfg.identifier,
        "pages_in_djvu": len(pages),
        "pages_range": [cfg.first_page, cfg.last_page],
        "notices": len(entries),
        "numbers_first_last": [entries[0].number, entries[-1].number] if entries else None,
        "missing_numbers": miss,
        "numbering_suspect_numbers": suspect_numbers(entries),
        "numbering_suspect_entries": [
            {
                "ordinal": e.ordinal,
                "view": e.page + 1,
                "printed_number": e.label,
                "title": e.title,
                "duplicate": e.duplicate,
            }
            for e in entries
            if e.suspect
        ],
        "resynchronisations": sum(1 for r in rejected if r.get("resync")),
        "notices_abnormal_passages": [
            a.local_label for a in artworks if "abnormal_passage_count" in a.flags
        ],
        "suffixed_entries": [e.label for e in entries if e.suffix],
        "rejected_headers_out_of_sequence": sum(1 for r in rejected if not r.get("resync")),
        "spans": len(spans),
        "spans_by_kind": dict(kinds),
        "spans_low_quality": sum(1 for s in spans.values() if s.quality_flag),
        "links": len(links),
        "links_proposed": sum(1 for lk in links if lk.status == LinkStatus.machine_proposed),
        "links_unresolved": sum(1 for lk in links if lk.status == LinkStatus.unresolved),
        "notices_followed_by_gap": sum(e.followed_by_gap for e in entries),
        "notices_numbering_suspect": sum(e.suspect for e in entries),
        "notices_column_ambiguous": [e.label for e in entries if e.column_ambiguous],
        "resolution_E0": dict(res_status),
        "resolved_with_pd_image": n_img,
        "djvu_sha256": djvu.sha256,
        "client_requests": client.requests,
        "seconds": round((datetime.now(UTC) - t0).total_seconds(), 1),
    }
    export.dump_json(out / "report.json", report)
    export.dump_json(out / "rejected_headers.json", rejected)
    return report
