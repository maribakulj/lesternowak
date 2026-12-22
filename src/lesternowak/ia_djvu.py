"""Voie `ia_djvu` : volume Internet Archive (djvu.xml, coordonnées des mots) -> slice.

Tout ce qui dépend du volume vient de `config/catalogues/<id>.yaml` (expressions régulières de
segmentation, plage de pages, référentiel, fiche de droits). Les passages sont des extraits exacts
de l'OCR brut (`ocr_raw`) ; aucun texte n'est produit par un modèle. Les catalogues du Met (1922,
1926) n'ont pas de numéro de notice : une notice va de son titre à sa ligne de crédit
(« Gift of …, 1906. »), l'œuvre locale est numérotée par rang dans le volume.

Mise en page (facultatif, `heading_outdent` > 0) : l'en-tête d'artiste et ses renvois sont en
retrait négatif, à gauche de la colonne de texte ; ils sont replacés à leur hauteur dans le flux,
djvu.xml ne suivant pas l'ordre de lecture pour la marge. Si l'OCR a séparé le nom (marge) de sa
suite (colonne), les deux extraits exacts sont gardés : attributs `artist` et `artist_given`, et
`artist_heading` = les deux extraits joints par une espace (ce champ n'est alors pas un extrait
contigu ; la citation vérifiable est celle des attributs). Le titre courant (« A — B ») sert au
seul contrôle `artist_heading_conflict` ; il ne remplace jamais l'artiste.

Réseau : `archive.org/download/<id>/<id>_djvu.xml` et `archive.org/metadata/<id>`, cache
`data/raw/ia/`, empreinte sha256, au plus 1 requête par seconde, User-Agent fixe, `Retry-After`
respecté une fois ; un 403 est un statut (arrêt consigné), jamais un obstacle à contourner.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import yaml
from lxml import etree
from rapidfuzz import fuzz

from lesternowak import export
from lesternowak.alto import AltoPage, Block, Line, Word, normalize_bbox, union
from lesternowak.content import content_flag
from lesternowak.gallica import Fetched, Opener, urllib_opener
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

IA_BASE = "https://archive.org"
USER_AGENT = "lesternowak/0.0.1 (recherche; client Internet Archive)"
MIN_INTERVAL_S = 1.0
IA_METADATA_KEYS = (
    "licenseurl",
    "possible-copyright-status",
    "rights",
    "copyright-region",
    "date",
    "publisher",
    "sponsor",
    "contributor",
    "scandate",
    "collection",
)
TEXT_ACTIONS = ("tdm", "publish_text", "redistribute_text", "remote_llm", "training")
IMAGE_REUSE_ACTIONS = ("publish_image", "redistribute_image", "tdm", "remote_llm", "training")
MET_OA = "https://www.metmuseum.org/about-the-met/policies-and-documents/open-access"


class IAStop(RuntimeError):
    """Arrêt volontaire après un 403/429 persistant."""


class IAHTTPError(RuntimeError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} sur {url}")
        self.status = status
        self.url = url


# --- client ------------------------------------------------------------------------------------


class IAClient:
    def __init__(
        self,
        cache_root: Path = Path("data/raw/ia"),
        opener: Opener = urllib_opener,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.cache_root, self.opener, self.clock, self.sleep, self.now = (
            cache_root,
            opener,
            clock,
            sleep,
            now,
        )
        self.last = -1e9
        self.requests = 0
        self.stop_file = cache_root / "_stop.json"

    def _read_cache(self, p: Path) -> Fetched | None:
        meta_p = p.with_name(p.name + ".meta.json")
        if not meta_p.exists() or not p.exists():
            return None
        meta = json.loads(meta_p.read_text("utf-8"))
        body = p.read_bytes()
        if hashlib.sha256(body).hexdigest() != meta["sha256"]:
            raise RuntimeError(f"cache corrompu : {p}")
        return Fetched(meta["url"], 200, body, meta["sha256"], meta["captured_at"], p, True)

    def _get(self, url: str) -> tuple[int, dict[str, str], bytes]:
        wait = MIN_INTERVAL_S - (self.clock() - self.last)
        if wait > 0:
            self.sleep(wait)
        self.last = self.clock()
        self.requests += 1
        try:
            return self.opener(url, {"User-Agent": USER_AGENT, "Accept": "*/*"})
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            return 0, {}, str(e).encode()[:200]

    def fetch(self, identifier: str, relname: str, url: str) -> Fetched:
        p = self.cache_root / identifier / relname
        hit = self._read_cache(p)
        if hit is not None:
            return hit
        if self.stop_file.exists():
            raise IAStop(f"{self.stop_file} présent : arrêt précédent après 403/429")
        status, headers, body = self._get(url)
        if status in (429, 503):
            ra = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            if ra.isdigit() and int(ra) <= 120:
                self.sleep(float(ra))
                status, headers, body = self._get(url)
        if status in (403, 429):
            self.cache_root.mkdir(parents=True, exist_ok=True)
            self.stop_file.write_text(
                json.dumps({"status": status, "url": url, "at": self.now().isoformat()}), "utf-8"
            )
            raise IAStop(f"{status} sur {url} : arrêt, non contourné")
        if status != 200:
            raise IAHTTPError(status, url)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        captured = self.now().isoformat(timespec="seconds")
        p.with_name(p.name + ".meta.json").write_text(
            json.dumps({"url": url, "status": 200, "sha256": sha, "captured_at": captured}), "utf-8"
        )
        return Fetched(url, 200, body, sha, captured, p)

    def djvu(self, identifier: str) -> Fetched:
        return self.fetch(
            identifier, "djvu.xml", f"{IA_BASE}/download/{identifier}/{identifier}_djvu.xml"
        )

    def metadata(self, identifier: str) -> Fetched:
        return self.fetch(identifier, "metadata.json", f"{IA_BASE}/metadata/{identifier}")


# --- lecture de djvu.xml -----------------------------------------------------------------------


def _layout(blocks: list[Block]) -> str:
    """Texte canonique d'une page : lignes séparées par « \\n », blocs par « \\n\\n »."""
    out: list[str] = []
    pos = 0
    for bi, b in enumerate(blocks):
        if bi:
            out.append("\n\n")
            pos += 2
        b.start = pos
        for li, ln in enumerate(b.lines):
            if li:
                out.append("\n")
                pos += 1
            ln.start = pos
            out.append(ln.text)
            pos += len(ln.text)
            ln.end = pos
        b.end = pos
    return "".join(out)


def _coords(s: str | None) -> tuple[float, float, float, float] | None:
    """`coords="x0,y1,x1,y0"` (origine en haut à gauche) -> (HPOS, VPOS, WIDTH, HEIGHT)."""
    try:
        x0, ya, x1, yb = (float(v) for v in (s or "").split(","))
    except ValueError:
        return None
    return (min(x0, x1), min(ya, yb), abs(x1 - x0), abs(ya - yb))


def parse_djvu(data: bytes) -> list[AltoPage]:
    """Une `AltoPage` par `OBJECT` (un paragraphe = un bloc ; coordonnées normalisées 0-1)."""
    root = etree.fromstring(
        data, parser=etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    )
    pages: list[AltoPage] = []
    for obj in root.iter("OBJECT"):
        pw, ph = float(obj.get("width") or 0), float(obj.get("height") or 0)
        if pw <= 0 or ph <= 0:
            raise ValueError("page djvu.xml sans dimensions")
        blocks: list[Block] = []
        for pi, para in enumerate(obj.iter("PARAGRAPH")):
            lines: list[Line] = []
            for ln in para.iter("LINE"):
                words: list[Word] = []
                for w in ln.iter("WORD"):
                    g = _coords(w.get("coords"))
                    text = (w.text or "").strip()
                    if g and text:
                        words.append(Word(text, normalize_bbox(*g, pw, ph)))
                if words:
                    bb = union([w.bbox for w in words])
                    src = (
                        bb[0] * pw,
                        bb[1] * ph,
                        (bb[2] - bb[0]) * pw,
                        (bb[3] - bb[1]) * ph,
                    )
                    lines.append(Line(" ".join(w.text for w in words), bb, src, words=words))
            if lines:
                blocks.append(Block(f"P{pi}", union([ln.bbox for ln in lines]), lines))
        pages.append(AltoPage(pw, ph, "djvu_pixel", blocks, [], _layout(blocks)))
    return pages


# --- dimensions en pouces (OCR dégradé) --------------------------------------------------------

IN_TO_CM = 2.54
_TOKEN = r"(?:\d{1,3}\s\d{1,2}/\d{1,2}|[0-9A-Za-z%$¢}{;|!,.]{1,9}?)"
DIMS_RE = re.compile(
    rf"(?P<dims>\bH\.*\s*(?P<h>{_TOKEN})\s*[i1l]n\b\.?\s*[,;]?\s*W\.*\s*(?P<w>{_TOKEN})\s*[i1l]n\b)"
)
_FRAC = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅛": 0.125, "⅜": 0.375, "⅝": 0.625, "⅞": 0.875}


def inch_token(tok: str) -> tuple[list[int], float | None]:
    """Jeton OCR d'une mesure en pouces -> (parties entières possibles, valeur exacte ou None).

    L'OCR écrase les fractions (« 38⅜ » devient « 383 », « 10½ » devient « 102 ») : le jeton peut
    donc être l'entier seul ou l'entier suivi d'un ou deux chiffres de fraction. Valeur exacte
    seulement pour un entier propre ou « N a/b » lisible ; sinon aucune valeur n'est inventée.
    """
    t = tok.strip(" .,;")
    m = re.fullmatch(r"(\d{1,3})\s+(\d{1,2})/(\d{1,2})", t)
    if m and int(m.group(3)):
        v = int(m.group(1)) + int(m.group(2)) / int(m.group(3))
        return [int(m.group(1))], v
    m = re.fullmatch(r"(\d{1,3})([½¼¾⅛⅜⅝⅞])", t)
    if m:
        return [int(m.group(1))], int(m.group(1)) + _FRAC[m.group(2)]
    m = re.match(r"\d+", t)
    if not m:
        return [], None
    digits = m.group(0)
    opts: list[int] = []
    for k, min_len in ((0, 1), (1, 2), (2, 4), (3, 5)):
        whole = int(digits[: len(digits) - k]) if len(digits) >= min_len else 0
        if 1 <= whole <= 200 and whole not in opts:
            opts.append(whole)
    return opts, None


def parse_dims_line(text: str) -> dict | None:
    """« H. 38⅜ in. W. 12 in. » -> options de pouces par axe ; cm seulement si non ambigu."""
    m = DIMS_RE.search(text)
    if not m:
        return None
    ho, hv = inch_token(m.group("h"))
    wo, wv = inch_token(m.group("w"))
    if not ho or not wo:
        return None
    return {
        "h_in_options": ho,
        "w_in_options": wo,
        "h_cm": round(hv * IN_TO_CM, 1) if hv is not None else None,
        "w_cm": round(wv * IN_TO_CM, 1) if wv is not None else None,
        "span": (m.start("dims"), m.end("dims")),
    }


# --- configuration -----------------------------------------------------------------------------


@dataclass
class IaSegmentation:
    skip_lines: list[re.Pattern]
    artist_header: re.Pattern
    artist_confirm: re.Pattern
    artist_end: re.Pattern
    title: re.Pattern
    credit_start: re.Pattern
    credit_year: re.Pattern
    credit_max_lines: int = 3
    bio_max_blocks: int = 2
    min_chars: int = 25
    # en-tête « nom seul » dans la marge, école, renvoi (tous facultatifs)
    artist_name_only: re.Pattern | None = None
    artist_school: re.Pattern | None = None
    artist_see: re.Pattern | None = None
    # mise en page ; 0 ou None : règle désactivée
    heading_outdent: float = 0.0  # retrait (fraction de largeur) de l'en-tête sous la colonne
    plate_max_chars: int = 0  # page sans ligne plus longue : planche, ignorée
    running_head: re.Pattern | None = None  # titre courant « A — B », centré en haut de page
    running_head_max_y: float = 0.12
    caption_byline: re.Pattern | None = None  # « BY QUENTIN MASSYS » : légende de planche
    title_reject_follow: re.Pattern | None = None  # ce qui suit un faux titre (signature)
    metadata_line: re.Pattern | None = None  # paragraphe de dimensions / signature
    attribution_label: re.Pattern | None = None  # « SCHOOL OF X » : attribution nuancée
    credit_words: tuple[str, ...] = ()  # premier mot d'un crédit, lu avec tolérance à l'OCR


@dataclass
class IaConfig:
    id: str
    identifier: str
    type: str
    language: str
    rights_sheet: str
    rights_id: str
    referential: str | None
    first_page: int
    last_page: int
    segmentation: IaSegmentation
    raw: dict


def load_ia_config(path: Path) -> IaConfig:
    d = yaml.safe_load(path.read_text("utf-8"))
    if d.get("source") != "internet_archive" or d.get("route") != "ia_djvu":
        raise ValueError(f"{path} : seule la voie ia_djvu est gérée ici")
    sg = d["segmentation"]
    rx = lambda k: re.compile(sg[k])  # noqa: E731
    seg = IaSegmentation(
        skip_lines=[re.compile(x) for x in sg.get("skip_lines", [])],
        artist_header=rx("artist_header"),
        artist_confirm=rx("artist_confirm"),
        artist_end=rx("artist_end"),
        title=rx("title"),
        credit_start=rx("credit_start"),
        credit_year=rx("credit_year"),
        credit_max_lines=int(sg.get("credit_max_lines", 3)),
        bio_max_blocks=int(sg.get("bio_max_blocks", 2)),
        min_chars=int(sg.get("min_chars", 25)),
        heading_outdent=float(sg.get("heading_outdent", 0)),
        credit_words=tuple(sg.get("credit_words", ())),
        plate_max_chars=int(sg.get("plate_max_chars", 0)),
        running_head_max_y=float(sg.get("running_head_max_y", 0.12)),
        **{
            k: rx(k) if sg.get(k) else None
            for k in (
                "artist_name_only",
                "artist_school",
                "artist_see",
                "running_head",
                "caption_byline",
                "title_reject_follow",
                "metadata_line",
                "attribution_label",
            )
        },
    )
    if "title" not in seg.title.groupindex:
        raise ValueError(f"{path} : segmentation.title doit définir le groupe « title »")
    pg = d.get("pages") or {}
    return IaConfig(
        id=d["id"],
        identifier=d["identifier"],
        type=d["type"],
        language=d.get("language", ""),
        rights_sheet=d["rights_sheet"],
        rights_id=d.get("rights_id", d["id"]),
        referential=d.get("referential"),
        first_page=int(pg.get("first", 1)),
        last_page=int(pg.get("last", 10**6)),
        segmentation=seg,
        raw=d,
    )


# --- segmentation en notices -------------------------------------------------------------------


@dataclass
class Heading:
    text: str  # ligne d'en-tête, extrait exact (deux extraits joints si nom séparé par l'OCR)
    name: str  # partie nom (avant la nationalité), extrait exact
    page: int
    start: int
    end: int
    given: tuple[int, int, str] | None = None  # suite du nom dans la colonne : extrait exact
    unreadable: bool = False  # nationalité et dates lues, nom abîmé


@dataclass
class Title:
    page: int
    start: int
    end: int
    text: str  # extrait exact de la page (peut tenir sur plusieurs lignes)


@dataclass
class IaNotice:
    ordinal: int
    artist: Heading | None
    lines: list[tuple[int, int, Line]] = field(default_factory=list)  # page, bloc, ligne
    credit: list[tuple[int, int, Line]] = field(default_factory=list)
    credit_open: bool = False
    title: Title | None = None
    dims: bool = False  # une ligne de dimensions (même illisible) a été vue
    flags: list[str] = field(default_factory=list)
    qualifier: tuple[int, Line] | None = None  # ligne d'attribution nuancée qui la couvre
    near_dims: bool = False  # ouverte parce que des dimensions suivent : jamais de la biographie

    def chars(self) -> int:
        return sum(len(ln.text) for _, _, ln in self.lines)


@dataclass
class Segmented:
    notices: list[IaNotice]
    headings: list[Heading]  # en-têtes d'artiste reconnus
    renvois: int
    heading_offsets: dict[int, list[int]]  # page -> offsets des en-têtes et renvois
    bio_blocks: list[tuple[int, list[str]]]  # (vue, lignes) des blocs écartés comme biographie


def _skip(seg: IaSegmentation, text: str) -> bool:
    return any(p.search(text) for p in seg.skip_lines)


_DIMS_LOOSE = re.compile(
    r"^\W{0,3}H\s*[.,:]\s*\W*(?:\d|[gIl](?:\d|\b))|\bH\s*[.,:].{0,14}?[iI1l]n\b.{0,6}W"
)
_JUNK_PREFIX = re.compile(r"^[^A-Za-z]{0,4}")
# deux mots en capitales n'importe où dans la ligne : un titre, même abîmé, pas une biographie
_CAPS_RUN = re.compile(r"[A-Z]{3,}[,;\u2019']?\s+(?:[A-Z]{1,3}\s+){0,2}[A-Z]{3,}")
_BIO_CUE = re.compile(
    r"born|died|pupil|stud|paint|work|lived|lives|academy|school|portrait|subject|landscape|genre",
    re.IGNORECASE,
)
_UPPER_START = re.compile(r"^\W*(?:\S{1,7}\s+)?\W*[A-Z]{3,}[,\u2019']?\s+\W*[A-Z]{2,}\b")


def column_left(page: AltoPage) -> float | None:
    """Bord gauche de la colonne de texte : 3e quartile des abscisses des lignes longues (les
    en-têtes et cotes, en marge, sont à gauche)."""
    xs = sorted(ln.bbox[0] for b in page.blocks for ln in b.lines if len(ln.text) > 35)
    return xs[(len(xs) * 3) // 4] if xs else None


_PARTIAL_TITLE = re.compile(
    r"^(?P<title>(?:[A-Z][A-Z\u2019'\-]*\s+)+[A-Z][A-Z\u2019'\-]*)(?=[,:]\s+(?:[A-Z]+\s+){0,2}[A-Z]*[a-z])"
)


def _is_signature(title: str, artist: Heading | None) -> bool:
    """Tous les mots du « titre » sont ceux du nom de l'artiste : une signature transcrite."""
    if artist is None:
        return False
    name = artist.name + (" " + artist.given[2] if artist.given else "")
    known = [w.upper() for w in re.findall(r"[^\W\d_]{3,}", name)]
    words = [w.upper() for w in re.findall(r"[^\W\d_]{3,}", title)]
    return (
        bool(words)
        and len(words) <= 3
        and all(any(fuzz.ratio(w, k) >= 75 for k in known) for w in words)
    )


def _is_credit(ln: Line, block_start: bool, seg: IaSegmentation) -> bool:
    """Ligne de crédit ; en tête de bloc, le premier mot est lu avec tolérance (« Beauest »)."""
    if seg.credit_start.match(ln.text):
        return True
    m = re.match(r"\W{0,3}([A-Za-z]{6,})\s+(?:of|from)\s+[A-Z]|\W{0,3}([A-Za-z]{6,}),\s", ln.text)
    if not (block_start and m):
        return False
    word = m[1] or m[2]
    return any(len(w) >= 6 and fuzz.ratio(word, w) >= 80 for w in seg.credit_words)


def match_title(page: AltoPage, blk: Block, li: int, seg: IaSegmentation) -> Title | None:
    """Titre de notice commençant à la ligne `li` (jusqu'à quatre lignes, éventuellement sur deux
    blocs) : au moins un mot de trois capitales, ni année ni suite de signature. Extrait exact par
    offsets."""
    start = blk.lines[li].start
    following = [ln for b in page.blocks for ln in b.lines if ln.start >= start][:4]
    text = page.text[start : following[-1].end]
    m = seg.title.match(text)
    partial = False
    if not m and li == 0:  # « THE CALMADY CHILDREN, also called… » : partie en capitales seule
        m = _PARTIAL_TITLE.match(text)
        partial = bool(m) and len(re.findall(r"[A-Z]{3,}", m["title"])) >= 2
        if not partial:
            return None
    if not m or m.start("title") > len(blk.lines[li].text):
        return None
    t = m["title"]
    if re.fullmatch(r"(?:MR|MRS|DR|MME|MLLE|ST)", t):  # abréviation seule : titre tronqué
        return None
    if seg.attribution_label and seg.attribution_label.match(t):
        return None
    if not re.search(r"[A-Z]{3}", t) or _DIMS_LOOSE.match(t):
        return None
    after = text[m.end() :].lstrip()
    year = re.search(r"(,?)\s*\b1[5-9]\d\d$", t)
    if year and not (  # « FRIEDLAND, 1807. (On June… » est un titre ; « BASTIDA 1906. » non
        li == 0
        and (year[1] or len(re.findall(r"[A-Z]{3,}", t)) >= 2)
        and re.match(r"\(|A\s|[A-Z][a-z]", after)
    ):
        return None
    if seg.title_reject_follow and seg.title_reject_follow.match(after):
        return None
    return Title(-1, start + m.start("title"), start + m.end("title"), t)


def _metadata_context(blk: Block, li: int, seg: IaSegmentation) -> bool:
    """La ligne `li` suit-elle, dans son bloc, des dimensions ou une signature ?"""
    if li == 0:
        return False
    if blk.lines[li - 1].text.rstrip().endswith("-"):
        return True
    before = [ln.text for ln in blk.lines[:li]]
    return any(
        _DIMS_LOOSE.search(t) or (seg.metadata_line and seg.metadata_line.search(t)) for t in before
    )


def _find_headings(
    pi: int, page: AltoPage, col: float | None, seg: IaSegmentation, skip_off: int | None = None
) -> tuple[list[tuple[float, Heading | None, int]], set[int]]:
    """En-têtes d'artiste et renvois (Heading None) d'une page : (y, en-tête, offset), et les
    offsets des lignes qu'ils consomment."""
    found: list[tuple[float, Heading | None, int]] = []
    used: set[int] = set()
    flat = [(b, i, ln) for b in page.blocks for i, ln in enumerate(b.lines)]
    # page sans marge (ou règle désactivée) : en-tête en tête de bloc seulement
    outdented = bool(
        seg.heading_outdent
        and col is not None
        and any(ln.bbox[0] <= col - seg.heading_outdent for _, _, ln in flat)
    )
    for blk, li, ln in flat:
        if outdented:
            if ln.bbox[0] > col - seg.heading_outdent:
                continue
        elif li:
            continue
        if ln.start == skip_off:  # titre courant
            continue
        junk = _JUNK_PREFIX.match(ln.text).end()
        body = ln.text[junk:]
        if not body or any(c.isdigit() for c in body.split()[0]):
            continue
        y = ln.bbox[1]
        if seg.artist_see and seg.artist_see.match(body):
            found.append((y, None, ln.start))
            used.add(ln.start)
            continue
        school = seg.artist_school and seg.artist_school.match(body)
        if not (seg.artist_header.match(body) or school):
            c = seg.artist_confirm.search(body)
            if outdented and c and c.start() < 60 and re.search(r";\s*born\b", body):
                # en-tête au nom abîmé : ne pas laisser courir l'artiste précédent
                h = Heading(
                    ln.text, body[: c.start()], pi, ln.start + junk, ln.start + junk + c.start()
                )
                h.unreadable = True
                found.append((y, h, ln.start))
                used.add(ln.start)
            continue
        cut = seg.artist_end.search(body)
        name = body[: cut.start()] if cut and not school else body
        if school:
            name = school.group(0)
        rest = body[len(name) :].lstrip(" .;,:")
        if re.match(r"\(\s*\d", rest):  # « HENRY CLAY. (1777-1852; … » : un sujet, pas un artiste
            continue
        a = ln.start + junk
        name_only = seg.artist_name_only and seg.artist_name_only.match(body)
        if name_only and not school:  # suite dans la colonne, à la même hauteur
            pair = next(
                (
                    other
                    for _, _, other in flat
                    if other is not ln
                    and col is not None
                    and other.bbox[0] > col - 0.02
                    and abs(other.bbox[1] - y) <= 0.015
                    and seg.artist_confirm.search(other.text)
                ),
                None,
            )
            if pair is not None:
                c = seg.artist_end.search(pair.text)
                given = pair.text[: c.start()] if c else pair.text
                if seg.artist_confirm.match(pair.text):  # la suite ne donne pas de prénom
                    given = ""
                h = Heading(
                    f"{ln.text} {pair.text}",
                    body,
                    pi,
                    a,
                    a + len(body),
                    (pair.start, pair.start + len(given), given) if given else None,
                )
                found.append((y, h, ln.start))
                used |= {ln.start, pair.start}
                continue
        if not school:
            window = " ".join(x.text for x in blk.lines[li : li + 3])[junk:]
            if len(blk.lines) == li + 1:  # suite dans un autre bloc (cotes et salles ignorées)
                k = next(i for i, f in enumerate(flat) if f[2] is ln)
                after = [
                    o.text
                    for _, _, o in flat[k + 1 :]
                    if len(o.text) > 8 and o.bbox[1] > y and not _skip(seg, o.text)
                ]
                window += " " + " ".join(after[:1])
            if not seg.artist_confirm.search(window[len(name) :]):
                continue
        h = Heading(ln.text, name, pi, a, a + len(name))
        found.append((y, h, ln.start))
        used.add(ln.start)
    return found, used


def _caption_offsets(page: AltoPage, seg: IaSegmentation) -> set[int]:
    """Légendes de planches insérées dans le texte : « TITRE / BY ARTISTE »."""
    out: set[int] = set()
    if not seg.caption_byline:
        return out
    flat = [ln for b in page.blocks for ln in b.lines]
    for i, ln in enumerate(flat):
        if seg.caption_byline.match(ln.text):
            out.add(ln.start)
            prev = flat[i - 1] if i else None
            if (
                prev is not None
                and 0 <= ln.bbox[1] - prev.bbox[1] <= 0.04
                and not re.search(r"[a-z.]", prev.text)
            ):
                out.add(prev.start)
    return out


def _running_head(page: AltoPage, col: float | None, seg: IaSegmentation):
    """(offset, (première clé, dernière clé) | None) du titre courant, ou (None, None)."""
    if not seg.running_head or col is None:
        return None, None
    for b in page.blocks:
        for ln in b.lines:
            if (
                ln.bbox[1] < seg.running_head_max_y
                and seg.running_head.match(ln.text)
                and (ln.bbox[0] > col + 0.03 or re.search("\\S\\s*[\u2014\u2013]\\s*\\S", ln.text))
            ):
                parts = [
                    p for p in re.split("[\u2014\u2013=]+|\\s-\\s*|-\\s+", ln.text) if p.strip()
                ]
                keys = [_name_key(p) for p in parts]
                if not keys or any(len(k) < 3 for k in keys):
                    return ln.start, None
                first, last = keys[0], keys[-1]
                return ln.start, (first, last) if first[:3] <= last[:3] else None
    return None, None


def _name_key(name: str) -> str:
    key = re.sub(r"[^A-Z]", "", re.split(r"[,;.(]", name)[0].upper())
    return "MAC" + key[2:] if key.startswith("MC") else key  # classement : « Mc » comme « Mac »


def _similar(a: str, b: str) -> bool:
    return fuzz.ratio(a, b) >= 75 or a.startswith(b) or b.startswith(a)


def heading_compatible(heading_name: str, head: tuple[str, str]) -> bool:
    """L'artiste peut-il figurer sur une page dont le titre courant va de `head[0]` à `head[1]`
    (volume alphabétique ; OCR toléré) ?"""
    key = _name_key(heading_name)
    if any(_similar(key, x) for x in head):
        return True
    return head[0][:3] <= key[:3] <= head[1][:3]


def segment_volume(pages: list[AltoPage], seg: IaSegmentation, first: int, last: int) -> Segmented:
    out: list[IaNotice] = []
    cur: IaNotice | None = None
    artist: Heading | None = None
    mode, bio_n = "between", 0
    headings: list[Heading] = []
    renvois = 0
    offsets: dict[int, list[int]] = {}
    bio: list[tuple[int, int, Line]] = []  # lignes en attente : biographie ou début de notice
    bio_blocks: list[tuple[int, list[str]]] = []
    qualifier: tuple[int, Line] | None = None
    heads: dict[int, tuple[str, str] | None] = {}

    def discard(lines: list[tuple[int, int, Line]]) -> None:
        by_block: dict[tuple[int, int], list[str]] = {}
        for pi_, bi_, ln_ in lines:
            by_block.setdefault((pi_, bi_), []).append(ln_.text)
        bio_blocks.extend((pi_ + 1, texts) for (pi_, _), texts in by_block.items())

    def close() -> None:
        nonlocal cur
        if cur is not None:
            cur.credit_open = False
            if cur.chars() >= seg.min_chars:
                out.append(cur)
        cur = None

    for pi in range(first - 1, min(last, len(pages))):
        page = pages[pi]
        if seg.plate_max_chars and not any(
            len(ln.text) > seg.plate_max_chars and re.search(r"[a-z]", ln.text)
            for b in page.blocks
            for ln in b.lines
        ):
            continue
        col = column_left(page)
        head_off, head = _running_head(page, col, seg)
        heads[pi] = head
        found, used = _find_headings(pi, page, col, seg, head_off)
        offsets[pi] = [o for _, _, o in found]
        captions = _caption_offsets(page, seg)
        stream: list = []  # (bloc, indice de bloc, indice de ligne, ligne) ou en-tête
        for bi, blk in enumerate(page.blocks):
            for li, ln in enumerate(blk.lines):
                if ln.start in used or ln.start in captions or ln.start == head_off:
                    continue
                margin_junk = (
                    seg.heading_outdent
                    and col is not None
                    and ln.bbox[0] <= col - seg.heading_outdent
                    and len(ln.text) <= 8
                )
                x0, y0, x1, y1 = (
                    ln.bbox
                )  # ligne renversée (légende de planche) : plus haute que large
                rotated = len(ln.text) >= 5 and (y1 - y0) * page.height > (x1 - x0) * page.width
                if not margin_junk and not rotated and not _skip(seg, ln.text):
                    stream.append((blk, bi, li, ln))
        # en-têtes et renvois replacés à leur hauteur
        for y, h, _ in sorted(found, key=lambda f: f[0]):
            at = next(
                (
                    k
                    for k, it in enumerate(stream)
                    if isinstance(it, tuple) and len(it) == 4 and it[3].bbox[1] >= y - 0.006
                ),
                len(stream),
            )
            stream.insert(at, (y, h))

        last_block = None
        bio_block = None
        for idx, item in enumerate(stream):
            if len(item) == 2:  # en-tête ou renvoi
                discard(bio)
                bio.clear()
                qualifier = None
                close()
                artist = item[1]
                if artist is None:
                    renvois += 1
                    mode = "between"
                else:
                    headings.append(artist)
                    mode, bio_n, bio_block = "bio", 0, None
                continue
            blk, bi, li, ln = item
            new_block = bi != last_block
            last_block = bi
            if new_block and cur is not None:
                cur.credit_open = False  # un crédit tient dans un seul paragraphe
            title = match_title(page, blk, li, seg)
            if title and _is_signature(title.text, artist):
                title = None
            if title:
                title.page = pi
            left = col is None or ln.bbox[0] <= col + 0.015
            at_start = li == 0 or blk.lines[li - 1].text.rstrip().endswith((".", ":"))
            label = bool(
                li == 0
                and len(ln.text) < 60
                and seg.attribution_label
                and seg.attribution_label.match(ln.text)
            )
            near_dims = False
            if mode == "bio":
                if (title and at_start) or label:
                    mode = "between"
                    discard(bio)
                    bio.clear()
                elif li == 0 and (
                    bio_n >= seg.bio_max_blocks
                    or _UPPER_START.match(ln.text)  # titre abîmé : la notice commence
                    or _near_entry_end(stream, idx, seg)
                ):
                    mode = "between"
                    near_dims = _near_entry_end(stream, idx, seg)
                    # la notice commence au premier titre abîmé des lignes en attente
                    k = next((k for k, x in enumerate(bio) if _CAPS_RUN.search(x[2].text)), None)
                    discard(bio if k is None else bio[:k])
                    if k is not None:
                        cur = IaNotice(len(out) + 1, artist, lines=bio[k:], near_dims=True)
                        cur.qualifier = qualifier
                    bio.clear()
                else:
                    if bio_block != bi:
                        bio_block = bi
                        bio_n += 1
                    bio.append((pi, bi, ln))
                    continue
            if label:
                if cur is not None and (cur.dims or cur.credit):
                    close()
                qualifier = (pi, ln)
                if cur is not None:
                    cur.qualifier = qualifier
            if (
                cur is not None
                and title
                and cur.title is None
                and seg.attribution_label
                and all(seg.attribution_label.match(x.text) for _, _, x in cur.lines)
            ):
                cur.title = title
            elif cur is not None and title:
                done = cur.dims or cur.credit
                if done and (li == 0 or left) and not _metadata_context(blk, li, seg):
                    close()
                elif (
                    not done
                    and not cur.near_dims
                    and cur.title is None
                    and at_start
                    and not _UPPER_START.match(cur.lines[0][2].text)
                ):
                    discard(cur.lines)  # reste de biographie : la notice repart de ce titre
                    cur = None
            if cur is None:
                if sum(c.isalpha() for c in ln.text) < 4:
                    continue  # parasite isolé : n'ouvre pas de notice
                if _is_credit(ln, li == 0, seg) and out and out[-1].credit:
                    continue  # second crédit orphelin : non rattaché
                cur = IaNotice(len(out) + 1, artist, title=title, near_dims=near_dims)
                cur.qualifier = qualifier
            cur.lines.append((pi, bi, ln))
            if _DIMS_LOOSE.search(ln.text) or parse_dims_line(ln.text):
                cur.dims = True
            if cur.credit_open:
                cur.credit.append((pi, bi, ln))
                if seg.credit_year.search(ln.text) or len(cur.credit) >= seg.credit_max_lines:
                    close()
            elif _is_credit(ln, li == 0, seg) and not cur.credit:
                cur.credit = [(pi, bi, ln)]
                if seg.credit_year.search(ln.text):
                    close()
                else:
                    cur.credit_open = True
    discard(bio)
    close()
    # un titre courant illisible (aucun artiste du volume ne lui ressemble) n'est pas un contrôle
    known = {_name_key(h.name) for h in headings}
    for i, n in enumerate(out, 1):
        n.ordinal = i
        head = heads.get(n.lines[0][0])
        if (
            head is not None
            and n.artist is not None
            and all(any(_similar(x, k) for k in known) for x in head)
            and not heading_compatible(n.artist.name, head)
        ):
            n.flags.append("artist_heading_conflict")
        if n.artist is not None and n.artist.unreadable:
            n.flags.append("artist_heading_conflict")
        if n.qualifier is not None:
            n.flags.append("attribution_qualified")
        if n.title is None:
            n.flags.append("title_missing")
        if _two_notices(n):
            n.flags.append("segmentation_uncertain")
    return Segmented(out, headings, renvois, offsets, bio_blocks)


def _near_entry_end(stream: list, idx: int, seg: IaSegmentation) -> bool:
    """Le bloc qui commence ici contient des dimensions ou un crédit, ou le bloc suivant commence
    par eux : ce n'est pas une biographie."""
    bi = stream[idx][1]
    after = []
    for it in stream[idx:]:
        if len(it) == 2:
            break
        if it[1] != bi:
            after = [it[3]]
            break
        if _DIMS_LOOSE.search(it[3].text) or _is_credit(it[3], it[2] == 0, seg):
            return True
    return any(_DIMS_LOOSE.search(x.text) or _is_credit(x, True, seg) for x in after)


def _two_notices(n: IaNotice) -> bool:
    """Fusion probable : deux jeux de dimensions portant chacun un titre, deux lignes « H. … » en
    tête de paragraphe, ou une liste de titres sans dimensions. Un second jeu sans second titre
    (diptyque, revers) n'en est pas une."""
    seen_dims, second_title, own_dims, listed, last = False, False, 0, 0, None
    for pi, bi, ln in n.lines:
        first_of_block = (pi, bi) != last
        last = (pi, bi)
        if parse_dims_line(ln.text) or _DIMS_LOOSE.search(ln.text):
            if second_title:
                return True
            seen_dims = True
            own_dims += first_of_block and bool(re.match(r"\W{0,3}H\b", ln.text))
        elif seen_dims and (
            _UPPER_START.match(ln.text)
            or (first_of_block and len(ln.text) < 30 and re.search(r"[A-Z]{4,}[.:]$", ln.text))
        ):
            second_title = True
        if first_of_block and len(ln.text) < 45 and re.search(r"[A-Z]{3}.*[.:]$", ln.text):
            listed += 1
    return own_dims >= 2 or (not seen_dims and listed >= 3)


def segment_ia(pages: list[AltoPage], seg: IaSegmentation, first: int, last: int) -> list[IaNotice]:
    return segment_volume(pages, seg, first, last).notices


# --- attributs locaux, avec offsets ------------------------------------------------------------


_MARGIN_NOISE = re.compile(r"(?:(?<=\n)|(?<= ))(?:Gallery|Stairway|[NS]\. ?[EW]\.)[ \n]+")


def clean_join(lines: list[str]) -> str:
    """Recolle les coupures de fin de ligne (« Hearn- » + « Fund ») ; texte sinon inchangé."""
    s = ""
    for t in lines:
        s = s[:-1] + t if s.endswith("-") and t[:1].islower() else (s + " " + t if s else t)
    return s.strip()


def artist_value(heading: Heading) -> str | None:
    """« ZORN, ANnperRs » -> « ANnperRs ZORN » (comparaison insensible à la casse)."""
    full = heading.name + (" " + heading.given[2] if heading.given else "")
    full = re.sub(r"\s*\([^)]*\)", "", full)
    sur, _, given = full.partition(",")
    sur, given = (re.sub(r"[\s.;,:]+$", "", x.strip()) for x in (sur, given))
    given = given.lstrip(" ;,.")
    return (f"{given} {sur}" if given else sur) or None


def extract_attrs(n: IaNotice, assets: dict[int, str], seg: IaSegmentation) -> list[dict]:
    """Attributs lus dans la notice ; `text == page.text[char_start:char_end]` (offsets de page)."""
    attrs: list[dict] = []

    def add(kind: str, pi: int, a: int, b: int, text: str, value) -> None:
        attrs.append(
            {
                "kind": kind,
                "asset_id": assets[pi],
                "char_start": a,
                "char_end": b,
                "text": text,
                "value": value,
            }
        )

    if n.artist is not None and n.artist.page in assets:
        h = n.artist
        add("artist", h.page, h.start, h.end, h.name, artist_value(h))
        if h.given:
            add("artist_given", h.page, *h.given, h.given[2])
    if n.title is not None:
        t = n.title
        value = clean_join(_MARGIN_NOISE.sub("", t.text).split("\n"))
        value = re.sub(r"[.;]?\s*\u2014$", "", value)  # « FRANKLIN. — (1706… »
        add("title", t.page, t.start, t.end, t.text, value)
    if n.qualifier is not None and n.qualifier[0] in assets:
        pi, ln = n.qualifier
        add("attribution_qualifier", pi, ln.start, ln.end, ln.text, ln.text)
    for pi, _, ln in n.lines:
        d = parse_dims_line(ln.text)
        if d:
            a, b = d.pop("span")
            add("dimensions", pi, ln.start + a, ln.start + b, ln.text[a:b], d)
            break
    if n.credit:
        pi0 = n.credit[0][0]
        same = [ln for pi, _, ln in n.credit if pi == pi0]
        a, b = same[0].start, same[-1].end
        text = clean_join([ln.text for ln in same])
        ym = seg.credit_year.search(text)
        year = None
        if ym:
            y = re.search(r"\d{4}", ym.group(0))
            year = int(y.group(0)) if y else None
        add(
            "credit",
            pi0,
            a,
            b,
            "\n".join(ln.text for ln in same),
            {"credit_line": text, "year": year},
        )
    return attrs


# --- droits ------------------------------------------------------------------------------------


def _sheet(cfg: IaConfig, root: Path) -> dict:
    data = yaml.safe_load((root / cfg.rights_sheet).read_text("utf-8"))
    for r in data["volumes"] if isinstance(data, dict) else data:
        if r.get("id") == cfg.rights_id:
            return r
    raise KeyError(f"fiche de droits introuvable : {cfg.rights_id}")


def text_rights(cfg: IaConfig, sheet: dict, ia_meta: dict, at: datetime) -> list[RightsDecision]:
    """Texte : selon `pd_status` de la fiche ; `unknown` ne devient jamais `allow`. La mention IA
    (licenseurl, possible-copyright-status) est consignée dans la base de la décision."""
    status = str(sheet.get("pd_status")).lower()
    decision = Decision.allow if status in ("true", "yes") else Decision.unknown
    ia = {k: ia_meta.get(k) for k in ("licenseurl", "possible-copyright-status", "rights")}
    ia_note = (
        "métadonnées Internet Archive : "
        + (
            ", ".join(f"{k}={v}" for k, v in ia.items() if v)
            or "aucune mention de licence ni de statut"
        )
        + " (la décision vient de la fiche d'inventaire, non de l'IA)"
    )
    return [
        RightsDecision(
            asset="text",
            action=a,
            decision=decision,
            basis=f"{sheet.get('pd_basis', '')} ; {ia_note}",
            evidence_url=sheet.get("evidence_url") or f"{IA_BASE}/metadata/{cfg.identifier}",
            checked_at=at,
        )
        for a in TEXT_ACTIONS
    ]


def met_image_rights(ref: dict, at: datetime) -> list[RightsDecision]:
    """Image du référentiel Met. Voie API Met : seulement `cc0`. Voie Wikimedia Commons (URL
    commons.wikimedia.org) : `cc0` -> mêmes actions ; `public_domain` -> `display_pilot` seul
    autorisé, les autres actions restent `unknown`. Sinon rien d'autorisé."""
    lic = ref.get("image_license")
    url = ref.get("image_url") or ""
    commons = urlparse(url).hostname == "commons.wikimedia.org"
    if lic not in ("cc0", "public_domain") or (lic == "public_domain" and not commons):
        return [
            RightsDecision(
                asset="images",
                action="display_pilot",
                decision=Decision.unknown,
                basis="licence d'image du référentiel non cc0",
                evidence_url=ref.get("collection_url", ""),
                checked_at=at,
            )
        ]
    if not commons:
        return [
            RightsDecision(
                asset="images",
                action=a,
                decision=Decision.allow,
                basis="Met Open Access, CC0 (champ image_license du référentiel local)",
                evidence_url=MET_OA,
                checked_at=at,
            )
            for a in ("display_pilot", *IMAGE_REUSE_ACTIONS)
        ]
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    evidence = "https://commons.wikimedia.org/wiki/File:" + quote(
        name.replace(" ", "_"), safe="_,()'"
    )
    label = "CC0" if lic == "cc0" else "domaine public"
    basis = (
        f"Wikimedia Commons (Wikidata P18), licence {label} ; objet du domaine public selon le Met"
    )
    allowed = ("display_pilot", *IMAGE_REUSE_ACTIONS) if lic == "cc0" else ("display_pilot",)
    out = [
        RightsDecision(
            asset="images",
            action=a,
            decision=Decision.allow,
            basis=basis,
            evidence_url=evidence,
            checked_at=at,
        )
        for a in allowed
    ]
    out += [
        RightsDecision(
            asset="images",
            action=a,
            decision=Decision.unknown,
            basis=basis + " ; action non autorisée par la seule licence d'affichage",
            evidence_url=evidence,
            checked_at=at,
        )
        for a in IMAGE_REUSE_ACTIONS
        if a not in allowed
    ]
    return out


# --- résolution --------------------------------------------------------------------------------


def _reason_category(reason: str) -> str:
    if "candidats restants" in reason:
        return "candidats multiples"
    if "artiste non concordant" in reason:
        return "artiste non concordant"
    if "aucun artiste local" in reason:
        return "artiste local absent"
    if "moins de 2" in reason:
        return "moins de 2 attributs concordants"
    return reason.split(" (")[0]


def _local_attrs(attrs: list[dict]):
    from lesternowak.referentials import LocalAttrs

    by = {a["kind"]: a for a in attrs}
    dims = (by.get("dimensions") or {}).get("value")
    if dims is None:
        return None
    cm = (dims["h_cm"], dims["w_cm"]) if dims["h_cm"] and dims["w_cm"] else None
    return LocalAttrs(
        dimensions_cm=cm,
        dimension_inch_options=(tuple(dims["h_in_options"]), tuple(dims["w_in_options"])),
    )


def title_counter_evidence(artworks: list[ArtworkRef], refs: dict) -> int:
    """Une fiche retenue par E2 est retirée si une autre notice du même artiste, de dimensions
    compatibles (ou non lues), porte un titre nettement plus proche de celui de la fiche. Le titre
    ne résout jamais rien : il ne fait qu'abstenir."""
    from lesternowak.referentials import _norm, _signals

    def near(a: ArtworkRef, title: str) -> float:
        return fuzz.token_set_ratio(_norm(a.title), _norm(title)) if a.title else 0.0

    by_artist: dict[str, list[ArtworkRef]] = {}
    for a in artworks:
        if a.artist_heading:
            by_artist.setdefault(a.artist_heading, []).append(a)
    hits = []
    for a in artworks:
        if not (a.resolution and a.resolution.status == "resolved"):
            continue
        ref = refs[a.resolution.candidates[0]]
        mine = near(a, ref.title)
        for b in by_artist.get(a.artist_heading or "", []):
            if b is a or (b.resolution and b.resolution.status == "resolved"):
                continue
            theirs = near(b, ref.title)
            if theirs < 60 or theirs - mine < 25:
                continue
            local = _local_attrs(b.local_attributes)
            if local is None or _signals(local, ref).dimensions:
                hits.append((a, ref, b))
                break
    for a, ref, b in hits:
        a.resolution = Resolution(
            status="unresolved",
            candidates=[ref.ref_id],
            signals=a.resolution.signals,
            reason=(
                f"[titre contraire] {ref.ref_id} « {ref.title} » : la notice "
                f"{b.artwork_local_id} « {b.title} » a un titre nettement plus proche"
            ),
        )
    return len(hits)


def resolve_notice(attrs: list[dict], refs) -> tuple[Resolution, str | None]:
    """E2 composite via `referentials.resolve` ; renvoie (résolution, catégorie de refus)."""
    from lesternowak.referentials import LocalAttrs, resolve

    by = {a["kind"]: a for a in attrs}
    dims = (by.get("dimensions") or {}).get("value")
    cred = (by.get("credit") or {}).get("value")
    if dims is None:
        return Resolution(
            status="unresolved", reason="[dimensions non lues] pas de ligne H./W. lisible"
        ), "dimensions non lues"
    if cred is None:
        return Resolution(
            status="unresolved", reason="[crédit non lu] pas de ligne de crédit"
        ), "crédit non lu"
    cm = (dims["h_cm"], dims["w_cm"]) if dims["h_cm"] and dims["w_cm"] else None
    local = LocalAttrs(
        artist=(by.get("artist") or {}).get("value"),
        credit_line=cred["credit_line"],
        accession_year=cred["year"],
        dimensions_cm=cm,
        dimension_inch_options=(tuple(dims["h_in_options"]), tuple(dims["w_in_options"])),
    )
    res = resolve(local, refs)
    if res.status == "resolved" and "attribution_qualifier" in by:
        # « SCHOOL OF X » : le maître ne départage pas entre des fiches d'artistes différents
        others = resolve(local.model_copy(update={"artist": None}), refs).candidates
        if len(others) > 1:
            res = res.model_copy(
                update={
                    "status": "unresolved",
                    "reason": "attribution nuancée : le maître ne départage pas les candidats",
                    "candidates": others,
                }
            )
    cat = None if res.status == "resolved" else _reason_category(res.reason)
    return (
        Resolution(
            status=res.status,
            mechanism={"E0": "E0", "E2": "E2_composite"}.get(res.evidence),
            signals=[s.model_dump() for s in res.signals[:5]],
            candidates=res.candidates[:10],
            reason=res.reason if res.status == "resolved" else f"[{cat}] {res.reason}",
        ),
        cat,
    )


# --- assemblage --------------------------------------------------------------------------------


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# drapeaux qui interdisent de proposer un lien ou de rapprocher la notice
_BLOCKING = ("segmentation_uncertain", "title_missing", "artist_heading_conflict")


def build_ia_volume(
    cfg: IaConfig,
    client: IAClient,
    out: Path,
    root: Path = Path("."),
    refs: list | None = None,
    log=print,
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    deps = {str(x).lower() for x in cfg.raw.get("referential_departments") or []}
    if refs is not None and deps:  # candidats limités aux départements du catalogue
        refs = [r for r in refs if r.department.lower() in deps]
    meta_f = client.metadata(cfg.identifier)
    djvu = client.djvu(cfg.identifier)
    assert djvu.body is not None and meta_f.body is not None
    ia_meta = json.loads(meta_f.body).get("metadata", {})
    pages = parse_djvu(djvu.body)
    seg = cfg.segmentation
    segmented = segment_volume(pages, seg, cfg.first_page, cfg.last_page)
    notices = segmented.notices
    sheet = _sheet(cfg, root)
    rights_text = text_rights(cfg, sheet, ia_meta, t0)
    run = Run(
        id="run_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "source": "internet_archive",
            "route": "ia_djvu",
            "identifier": cfg.identifier,
            "djvu_sha256": djvu.sha256,
            "rule": "E1 notice_structure",
            "text_fidelity": "ocr_raw",
            "referential": cfg.referential,
        },
        started_at=t0,
    )

    used_pages = sorted(
        {pi for n in notices for pi, _, _ in n.lines} | {n.artist.page for n in notices if n.artist}
    )
    assets: dict[int, SourceAsset] = {}
    for pi in used_pages:
        txt = pages[pi].text
        assets[pi] = SourceAsset(
            id="ia_" + _sha(f"{cfg.identifier}|{pi + 1}|{txt}")[:12],
            url=f"{IA_BASE}/details/{cfg.identifier}/page/n{pi}/mode/1up",
            sha256=_sha(txt),
            captured_at=datetime.fromisoformat(djvu.captured_at),
            media_type="text/plain; charset=utf-8; source=djvu.xml (texte canonique de la page)",
            local_path=str(djvu.path),
        )
    asset_id = {pi: a.id for pi, a in assets.items()}
    ref_by_id = {r.ref_id: r for r in refs or []}

    spans: dict[str, Span] = {}
    artworks: list[ArtworkRef] = []
    links: list[Link] = []
    resolutions: list[dict] = []
    reasons: Counter[str] = Counter()
    notice_spans: dict[str, list[str]] = {}
    for n in notices:
        local_id = f"{cfg.id}#{n.ordinal}"
        attrs = extract_attrs(n, asset_id, seg)
        title = next((a for a in attrs if a["kind"] == "title"), None)
        art = ArtworkRef(
            id="loc_" + _sha(local_id)[:12],
            artwork_local_id=local_id,
            local_label=title["value"] if title else n.lines[0][2].text,
            artist_heading=n.artist.text if n.artist else None,
            title=title["value"] if title else "",
            local_attributes=attrs,
            flags=list(n.flags),
        )
        blocked = [f for f in _BLOCKING if f in n.flags]
        if blocked:
            art.resolution = Resolution(
                status="unresolved", reason=f"[{blocked[0]}] notice non fiable, non rapprochée"
            )
            reasons[blocked[0]] += 1
        elif refs is None or not cfg.referential:
            art.resolution = Resolution(
                status="unresolved", reason="[sans référentiel] aucun référentiel chargé"
            )
            reasons["sans référentiel"] += 1
        else:
            art.resolution, cat = resolve_notice(attrs, refs)
            if cat:
                reasons[cat] += 1
        artworks.append(art)
        # un span par page (extrait contigu exact, sans paragraphes de repérage en tête ou en queue)
        by_page: dict[int, list[Line]] = {}
        for pi, _, ln in n.lines:
            by_page.setdefault(pi, []).append(ln)
        ids = []
        runs: list[tuple[int, list[Line]]] = []  # coupés là où un en-tête s'intercale
        for pi, lns in sorted(by_page.items()):
            cuts = segmented.heading_offsets.get(pi, [])
            run_lines = [lns[0]]
            for ln in lns[1:]:
                if any(run_lines[-1].start < o < ln.start for o in cuts):
                    runs.append((pi, run_lines))
                    run_lines = []
                run_lines.append(ln)
            runs.append((pi, run_lines))
        for para, (pi, lns) in enumerate(runs):
            start, end = lns[0].start, lns[-1].end
            text = pages[pi].text[start:end]
            sid = "spn_" + _sha(f"{asset_id[pi]}|{start}|{end}|{text}")[:12]
            spans[sid] = Span(
                id=sid,
                asset_id=asset_id[pi],
                section_label=f"notice {n.ordinal}",
                paragraph_index=para,
                char_start=start,
                char_end=end,
                text=text,
                text_fidelity="ocr_raw",
                content_flag=content_flag(
                    text, cfg.language, heading=title["text"] if title else None
                ),
                page_refs=[
                    PageRef(
                        view=pi + 1,
                        page_label=None,
                        bbox=union([ln.bbox for ln in lns]),
                        source_bbox=union([ln.src_bbox for ln in lns]),
                        source_coordinate_system=f"djvu_xml:pixel:{pages[pi].width:g}x{pages[pi].height:g}",
                    )
                ],
            )
            ids.append(sid)
        notice_spans[art.id] = ids

    # collisions : une même fiche de référentiel ne peut pas désigner deux notices
    claimed: dict[str, list[ArtworkRef]] = {}
    for a in artworks:
        if a.resolution and a.resolution.status == "resolved":
            claimed.setdefault(a.resolution.candidates[0], []).append(a)
    collisions = 0
    for ref_id, arts in claimed.items():
        if len(arts) > 1:
            collisions += 1
            for a in arts:
                a.resolution = Resolution(
                    status="unresolved",
                    candidates=[ref_id],
                    signals=a.resolution.signals if a.resolution else [],
                    reason=f"[fiche revendiquée par {len(arts)} notices] {ref_id}",
                )
                reasons["fiche revendiquée par plusieurs notices"] += 1
    contradicted = title_counter_evidence(artworks, ref_by_id)
    if contradicted:
        reasons["titre contraire"] += contradicted
    for a in artworks:
        r = a.resolution
        if r and r.status == "resolved":
            ref = ref_by_id[r.candidates[0]]
            a.external_ids = [{"scheme": cfg.referential, "ref_id": ref.ref_id}]
            resolutions.append(
                {
                    "artwork_id": a.id,
                    "ref_id": ref.ref_id,
                    "mechanism": r.mechanism,
                    "signals": r.signals,
                    "title": ref.title,
                    "artist": ref.artist,
                    "accession_number": ref.accession_number,
                    "credit_line": ref.credit_line,
                    "collection_url": ref.collection_url,
                    "image_url": ref.image_url,
                    "image_license": ref.image_license,
                }
            )
    res_by_art = {r["artwork_id"]: r for r in resolutions}
    for a in artworks:
        rights = list(rights_text)
        if a.id in res_by_art:
            rights += met_image_rights(res_by_art[a.id], t0)
        blocked = [f for f in _BLOCKING if f in a.flags]
        for sid in notice_spans[a.id]:
            sp = spans[sid]
            first = a.local_label or ""
            links.append(
                Link(
                    id="lnk_" + _sha(f"{a.id}|{sid}|notice_structure")[:12],
                    artwork_id=a.id,
                    span_id=sid,
                    role=PassageFunction.unclassified,
                    evidence=[
                        Evidence(
                            mechanism="notice_structure",
                            quoted_heading=first,
                            explanation=(
                                f"E1 : passage de la notice n° {a.artwork_local_id.split('#')[-1]} "
                                f"(rang dans le volume ; « {first} »), entre le début de la "
                                "notice et sa ligne de crédit ; rattachement par la structure de "
                                "notice, non validé."
                            ),
                        )
                    ],
                    status=LinkStatus.unresolved if blocked else LinkStatus.machine_proposed,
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
    ia_subset = {k: ia_meta.get(k) for k in IA_METADATA_KEYS}
    export.dump_json(
        out / "surrogate.json",
        {
            "publication_url": f"{IA_BASE}/details/{cfg.identifier}",
            "title": ia_meta.get("title", ""),
            "author": str(ia_meta.get("creator", "")),
            "publisher": str(ia_meta.get("publisher", "")),
            "date": ia_meta.get("date", ""),
            "license_url": ia_meta.get("licenseurl") or "",
            "ia_metadata": ia_subset,
            "metadata_sha256": meta_f.sha256,
            "djvu_sha256": djvu.sha256,
            "captured_at": djvu.captured_at,
        },
    )
    n_res = sum(1 for a in artworks if a.resolution and a.resolution.status == "resolved")
    cc0 = sum(1 for r in resolutions if r["image_license"] == "cc0" and r["image_url"])
    displayable = sum(
        1 for r in resolutions if r["image_license"] in ("cc0", "public_domain") and r["image_url"]
    )
    amb = sum(
        1
        for a in artworks
        if a.resolution
        and a.resolution.status == "unresolved"
        and a.resolution.reason.startswith("[candidats multiples]")
    )
    kinds = Counter(at["kind"] for a in artworks for at in a.local_attributes)
    report = {
        "catalogue": cfg.id,
        "identifier": cfg.identifier,
        "pages_in_djvu": len(pages),
        "pages_range": [cfg.first_page, cfg.last_page],
        "notices": len(artworks),
        "spans": len(spans),
        "links": len(links),
        "attributes": dict(kinds),
        "artist_headings": len(segmented.headings),
        "artist_headings_split": sum(1 for h in segmented.headings if h.given),
        "renvois": segmented.renvois,
        "bio_blocks": len(segmented.bio_blocks),
        "bio_blocks_over_4_lines": sum(1 for _, t in segmented.bio_blocks if len(t) > 4),
        "bio_long_without_cue": [
            {"view": v, "first_line": t[0]}
            for v, t in segmented.bio_blocks
            if len(t) > 4 and not _BIO_CUE.search(" ".join(t))
        ],
        "flags": dict(Counter(f for a in artworks for f in a.flags).most_common()),
        "links_unresolved": sum(1 for lk in links if lk.status == LinkStatus.unresolved),
        "spans_no_analysis": sum(1 for sp in spans.values() if sp.content_flag == "no_analysis"),
        "resolved": n_res,
        "resolved_E2": sum(
            1
            for a in artworks
            if a.resolution
            and a.resolution.mechanism == "E2_composite"
            and a.resolution.status == "resolved"
        ),
        "unresolved": len(artworks) - n_res,
        "unresolved_by_reason": dict(reasons.most_common()),
        "ambiguous_notices_ge2_candidates": amb,
        "met_objects_claimed_by_several_notices": collisions,
        "resolved_with_cc0_image": cc0,
        "resolved_with_displayable_image": displayable,
        "ia_metadata": ia_subset,
        "djvu_sha256": djvu.sha256,
        "client_requests": client.requests,
        "seconds": round((datetime.now(UTC) - t0).total_seconds(), 1),
    }
    export.dump_json(out / "report.json", report)
    return report
