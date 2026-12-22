"""Référentiels d'œuvres locaux (lot C2) et résolveur E0 / E2 composite (ADR 0003).

Les fiches de collection sont mises en cache sous `data/ref/<source>.jsonl` (ignoré par Git) et
servent de liste fermée de candidats. Le résolveur ne conclut jamais sur le titre ou l'artiste
seuls ; en cas de doute il retourne `unresolved` avec la raison et les candidats en lice.
"""

# ruff: noqa: RUF001, RUF002
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

MET_API = "https://collectionapi.metmuseum.org/public/collection/v1"
USER_AGENT = "lesternowak/0.0.1 (recherche; référentiel local)"
DIM_TOLERANCE_CM = 2.0
CREDIT_THRESHOLD = 0.9
ARTIST_THRESHOLD = 0.85
IN_TO_CM = 2.54

ImageLicense = Literal["cc0", "public_domain", "restricted", "unknown"]


class OtherNumber(BaseModel):
    scheme: str  # ex. "Villot", "Both de Tauzia", "inv_ancien", "Delteil"
    value: str
    source: str  # provenance de l'attribut (URL ou champ de la source)
    state: str = ""  # estampes : état cité par le référentiel (« VI/IX »), hors clé d'œuvre


class ReferenceArtwork(BaseModel):
    ref_id: str  # "<source>:<external_id>"
    source: str
    external_id: str
    accession_number: str = ""
    title: str = ""
    artist: str = ""
    artist_dates: str = ""
    date: str = ""
    medium: str = ""
    dimensions_raw: str = ""
    dimensions_cm: tuple[float, float] | None = None  # (hauteur, largeur)
    credit_line: str = ""
    accession_year: int | None = None
    department: str = ""
    collection_url: str = ""
    image_url: str = ""
    image_license: ImageLicense = "unknown"
    is_public_domain: bool = False
    other_numbers: list[OtherNumber] = Field(default_factory=list)
    object_type: str = ""  # ex. « Print » (AIC `artwork_type_title`)
    catalogue_display: str = ""  # AIC : champ HTML brut, conservé tel quel
    retrieved_at: str = ""
    source_url: str = ""


# --- dimensions -----------------------------------------------------------------------------

_FRACS = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅓": " 1/3", "⅔": " 2/3", "⅛": " 1/8"}
_NUM = r"(\d+(?:[.,]\d+)?(?:\s+\d+/\d+)?|\d+/\d+)"


def _to_float(s: str) -> float:
    s = s.strip().replace(",", ".")
    total = 0.0
    for part in s.split():
        if "/" in part:
            a, b = part.split("/")
            total += int(a) / int(b)
        else:
            total += float(part)
    return total


def parse_dimensions(raw: str) -> tuple[float, float] | None:
    """(hauteur, largeur) en cm, ou None. Priorité à la valeur en cm ; sinon pouces convertis.

    Formes : « 28 13/16 × 36 3/4 in. (73.2 × 93.4 cm) », « H. 28 1/2 in.; W. 36 in. »,
    « 73 × 93 cm ». Les mesures à trois dimensions ou sans unité ne sont pas interprétées.
    """
    if not raw:
        return None
    for k, v in _FRACS.items():
        raw = raw.replace(k, v)
    raw = raw.replace("x", "×").replace("X", "×")
    m = re.search(rf"{_NUM}\s*×\s*{_NUM}\s*cm", raw)
    if m and "×" not in raw[m.end() : m.end() + 6]:
        return (_to_float(m.group(1)), _to_float(m.group(2)))
    m = re.search(rf"{_NUM}\s*×\s*{_NUM}\s*(?:in\b|inches|po\b)", raw)
    if m:
        return (_to_float(m.group(1)) * IN_TO_CM, _to_float(m.group(2)) * IN_TO_CM)
    m = re.search(rf"H\w*\.?\s*{_NUM}\s*(in|cm)?[^W]*?W\w*\.?\s*{_NUM}\s*(in|cm)?", raw)
    if m:
        unit = m.group(4) or m.group(2) or "in"
        k = IN_TO_CM if unit == "in" else 1.0
        return (_to_float(m.group(1)) * k, _to_float(m.group(3)) * k)
    return None


# --- cache JSONL ----------------------------------------------------------------------------


def cache_path(source: str, root: Path = Path("data/ref")) -> Path:
    return root / f"{source}.jsonl"


def load_cache(path: Path) -> list[ReferenceArtwork]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                out.append(ReferenceArtwork.model_validate_json(line))
    return out


def append_cache(path: Path, ref: ReferenceArtwork) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(ref.model_dump_json() + "\n")


# --- HTTP poli ------------------------------------------------------------------------------


class PoliteClient:
    """GET JSON limité en débit, avec backoff sur 429/5xx et respect de `Retry-After`."""

    def __init__(
        self,
        max_per_sec: float,
        max_retries: int = 6,
        sleep=time.sleep,
        headers: dict[str, str] | None = None,
    ):
        self.min_interval = 1.0 / max_per_sec
        self.max_retries = max_retries
        self._last = 0.0
        self._sleep = sleep
        self.headers = headers or {}
        self.requests = 0

    def get_json(self, url: str, body: dict | None = None) -> dict | None:
        """None si 404 (statut consigné par l'appelant) ; lève sur échec persistant.
        Avec `body` : POST JSON (recherche AIC)."""
        for attempt in range(self.max_retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            hdrs = {"User-Agent": USER_AGENT, **self.headers}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                hdrs["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=hdrs)
            self.requests += 1
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code == 403:
                    raise RuntimeError(f"403 sur {url} : arrêt (statut, pas un obstacle)") from e
                if e.code in (429, 500, 502, 503, 504):
                    ra = e.headers.get("Retry-After")
                    delay = float(ra) if ra and ra.isdigit() else min(2.0**attempt, 60.0)
                    self._sleep(delay)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                self._sleep(min(2.0**attempt, 60.0))
        raise RuntimeError(f"échec persistant sur {url}")


# --- Met ------------------------------------------------------------------------------------


def met_to_ref(obj: dict, retrieved_at: str) -> ReferenceArtwork:
    oid = str(obj["objectID"])
    pd = bool(obj.get("isPublicDomain"))
    img = obj.get("primaryImage") or ""
    year = obj.get("accessionYear") or ""
    dims = obj.get("dimensions") or ""
    parsed = parse_dimensions(dims)
    if parsed is None:  # repli sur les mesures structurées (cm), élément « Overall » sinon premier
        for el in obj.get("measurements") or []:
            mm = el.get("elementMeasurements") or {}
            if mm.get("Height") and mm.get("Width"):
                parsed = (float(mm["Height"]), float(mm["Width"]))
                if el.get("elementName") == "Overall":
                    break
    return ReferenceArtwork(
        ref_id=f"met:{oid}",
        source="met",
        external_id=oid,
        accession_number=obj.get("accessionNumber") or "",
        title=obj.get("title") or "",
        artist=obj.get("artistDisplayName") or "",
        artist_dates=obj.get("artistDisplayBio") or "",
        date=obj.get("objectDate") or "",
        medium=obj.get("medium") or "",
        dimensions_raw=dims,
        dimensions_cm=parsed,
        credit_line=obj.get("creditLine") or "",
        accession_year=int(year) if year.isdigit() else None,
        department=obj.get("department") or "",
        collection_url=obj.get("objectURL") or "",
        image_url=img if (pd and img) else "",
        image_license="cc0" if (pd and img) else ("restricted" if img else "unknown"),
        is_public_domain=pd,
        other_numbers=[],
        retrieved_at=retrieved_at,
        source_url=f"{MET_API}/objects/{oid}",
    )


def build_met(
    department: str,
    cache_dir: Path = Path("data/ref"),
    client: PoliteClient | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    client = client or PoliteClient(max_per_sec=2.5)
    deps = client.get_json(f"{MET_API}/departments") or {}
    ids = [
        d["departmentId"]
        for d in deps.get("departments", [])
        if d["displayName"].lower() == department.lower()
    ]
    if not ids:
        raise ValueError(f"département Met inconnu : {department!r}")
    listing = client.get_json(f"{MET_API}/objects?departmentIds={ids[0]}") or {}
    object_ids = listing.get("objectIDs") or []
    path = cache_path("met", cache_dir)
    done = {r.external_id for r in load_cache(path)}
    todo = [i for i in object_ids if str(i) not in done]
    log(f"met/{department} : {len(object_ids)} ids, {len(done)} en cache, {len(todo)} à récupérer")
    t0 = time.monotonic()
    missing = 0
    for n, oid in enumerate(todo, 1):
        obj = client.get_json(f"{MET_API}/objects/{oid}")
        if obj is None:
            missing += 1
            continue
        append_cache(path, met_to_ref(obj, datetime.now(UTC).isoformat(timespec="seconds")))
        if n % 200 == 0:
            log(f"  {n}/{len(todo)} ({time.monotonic() - t0:.0f} s)")
    return {
        "listed": len(object_ids),
        "fetched": len(todo) - missing,
        "missing_404": missing,
        "seconds": round(time.monotonic() - t0, 1),
    }


# --- Met : export officiel CC0 MetObjects.csv (voie en volume, sans API) -------------------------

MET_CSV_URL = "https://media.githubusercontent.com/media/metmuseum/openaccess/master/MetObjects.csv"
MET_CSV_PAGE = "https://github.com/metmuseum/openaccess"
# European Paintings ; les portraits de momies cités par Mummy Portraits sont catalogués par le Met
# en Egyptian Art (ex. 66.99.141, 25.184.20) ; Greek and Roman Art par prudence.
MET_CSV_DEPARTMENTS = ("European Paintings", "Egyptian Art", "Greek and Roman Art")


def met_csv_to_ref(row: dict[str, str], retrieved_at: str, source_url: str) -> ReferenceArtwork:
    """Ligne de `MetObjects.csv` -> `ReferenceArtwork`, même schéma que la voie API.

    Le CSV ne porte aucune URL d'image : `image_url` reste vide et la licence d'image `unknown`
    (jamais devinée ; voir `fetch_met_images`)."""
    oid = row["Object ID"].strip()
    year = (row.get("AccessionYear") or "").strip()[:4]
    dims = row.get("Dimensions") or ""
    link = (row.get("Link Resource") or "").strip()
    if link.startswith("http://"):
        link = "https://" + link[len("http://") :]
    return ReferenceArtwork(
        ref_id=f"met:{oid}",
        source="met",
        external_id=oid,
        accession_number=row.get("Object Number") or "",
        title=row.get("Title") or "",
        artist=row.get("Artist Display Name") or "",
        artist_dates=row.get("Artist Display Bio") or "",
        date=row.get("Object Date") or "",
        medium=row.get("Medium") or "",
        dimensions_raw=dims,
        dimensions_cm=parse_dimensions(dims),
        credit_line=row.get("Credit Line") or "",
        accession_year=int(year) if year.isdigit() else None,
        department=row.get("Department") or "",
        collection_url=link,
        image_url="",
        image_license="unknown",
        is_public_domain=(row.get("Is Public Domain") or "").strip().lower() == "true",
        other_numbers=[],
        retrieved_at=retrieved_at,
        source_url=source_url,
    )


def _csv_text_lines(chunks: Iterator[bytes]) -> Iterator[str]:
    """Octets -> lignes (fins conservées, pour les champs CSV multilignes), BOM UTF-8 retiré."""
    import codecs

    dec = codecs.getincrementaldecoder("utf-8-sig")(errors="replace")
    buf = ""
    for chunk in chunks:
        buf += dec.decode(chunk)
        *lines, buf = buf.split("\n")
        for ln in lines:
            yield ln + "\n"
    buf += dec.decode(b"", final=True)
    if buf:
        yield buf


def build_met_csv(
    departments: tuple[str, ...] | list[str] = MET_CSV_DEPARTMENTS,
    cache_dir: Path = Path("data/ref"),
    url: str = MET_CSV_URL,
    open_url: Callable[[urllib.request.Request], object] | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    """Référentiel Met depuis l'export officiel CC0 (une requête GET, lecture en flux).

    Le CSV complet n'est jamais écrit sur disque : seules les lignes des départements demandés
    sont conservées dans `data/ref/met.jsonl` (réécrit en entier, atomiquement). Refuse un pointeur
    Git LFS ou tout contenu qui n'a pas l'en-tête attendu."""
    import csv
    import hashlib

    csv.field_size_limit(10**9)
    wanted = {d.lower() for d in departments}
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = open_url or (lambda r: urllib.request.urlopen(r, timeout=120))
    h = hashlib.sha256()
    size = 0
    t0 = time.monotonic()
    now = datetime.now(UTC).isoformat(timespec="seconds")

    resp = opener(req)
    headers = getattr(resp, "headers", None)
    meta = {
        "etag": headers.get("ETag") if headers else None,
        "last_modified": headers.get("Last-Modified") if headers else None,
    }

    def chunks() -> Iterator[bytes]:
        nonlocal size
        while chunk := resp.read(1 << 20):  # type: ignore[attr-defined]
            h.update(chunk)
            size += len(chunk)
            yield chunk

    path = cache_path("met", cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    n_read = n_kept = 0
    per_dept: dict[str, int] = {}
    try:
        with tmp.open("w", encoding="utf-8") as out:
            rd = csv.reader(_csv_text_lines(chunks()))
            header = next(rd, None)
            if not header:
                raise RuntimeError("MetObjects.csv : flux vide")
            if header[0].startswith("version https://git-lfs"):
                raise RuntimeError("pointeur Git LFS reçu au lieu du CSV : URL brute LFS requise")
            if "Object ID" not in header or "Department" not in header:
                raise RuntimeError(f"en-tête inattendu : {header[:5]}")
            for row in rd:
                n_read += 1
                if len(row) != len(header):
                    continue
                d = dict(zip(header, row, strict=True))
                if d["Department"].strip().lower() not in wanted:
                    continue
                out.write(met_csv_to_ref(d, now, url).model_dump_json() + "\n")
                n_kept += 1
                per_dept[d["Department"]] = per_dept.get(d["Department"], 0) + 1
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        close = getattr(resp, "close", None)
        if close:
            close()
    tmp.replace(path)
    log(f"met csv : {n_read} lignes lues, {n_kept} conservées")
    return {
        "url": url,
        "bytes": size,
        "sha256": h.hexdigest(),
        **meta,
        "rows_read": n_read,
        "kept": n_kept,
        "per_department": per_dept,
        "departments": list(departments),
        "out": str(path),
        "seconds": round(time.monotonic() - t0, 1),
    }


def resolved_met_ids(slice_dirs: list[Path]) -> list[str]:
    """Identifiants Met (`met:<id>`) des objets résolus par un volume : `artworks.jsonl`, entrées
    dont la résolution n'est pas `unresolved` et qui portent un `ref_id` Met."""
    out: dict[str, None] = {}
    for d in slice_dirs:
        f = d / "artworks.jsonl"
        if not f.exists():
            continue
        for line in f.read_text("utf-8").splitlines():
            if not line.strip():
                continue
            a = json.loads(line)
            if (a.get("resolution") or {}).get("status") not in (None, "resolved"):
                continue
            for e in a.get("external_ids") or []:
                rid = e.get("ref_id", "")
                if rid.startswith("met:"):
                    out[rid] = None
    return list(out)


def _met_object_fetch(url: str) -> tuple[int, dict | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None


def fetch_met_images(
    ref_ids: list[str],
    cache_dir: Path = Path("data/ref"),
    fetch: Callable[[str], tuple[int, dict | None]] = _met_object_fetch,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> dict:
    """Complète `image_url` / `image_license` des objets Met demandés (résolus par un volume),
    via `/objects/{id}` : au plus 1 requête/s, aucun nouvel essai, arrêt au premier 403/429 (ou
    toute réponse hors 200/404), statut consigné dans `data/ref/met-images-status.jsonl`.
    Mêmes règles que la voie API : image gardée seulement si `isPublicDomain` (CC0)."""
    path = cache_path("met", cache_dir)
    refs = load_cache(path)
    by_id = {r.ref_id: r for r in refs}
    log_path = cache_dir / "met-images-status.jsonl"
    done: set[str] = set()
    if log_path.exists():
        for ln in log_path.read_text("utf-8").splitlines():
            if ln.strip() and json.loads(ln)["status"] in (200, 404):
                done.add(json.loads(ln)["ref_id"])
    todo = [i for i in dict.fromkeys(ref_ids) if i in by_id and i not in done]
    stats: dict = {"requested": len(todo), "updated": 0, "not_found": 0, "requests": 0}
    stats["stopped"] = None
    last = 0.0
    for rid in todo:
        wait = 1.0 - (time.monotonic() - last)
        if last and wait > 0:
            sleep(wait)
        last = time.monotonic()
        status, obj = fetch(f"{MET_API}/objects/{by_id[rid].external_id}")
        stats["requests"] += 1
        at = datetime.now(UTC).isoformat(timespec="seconds")
        entry = {"ref_id": rid, "status": status, "at": at}
        if status == 200 and obj is not None:
            img = obj.get("primaryImage") or ""
            pd = bool(obj.get("isPublicDomain"))
            r = by_id[rid]
            r.image_url = img if (pd and img) else ""
            r.image_license = "cc0" if (pd and img) else ("restricted" if img else "unknown")
            stats["updated"] += 1
        elif status == 404:
            stats["not_found"] += 1
        else:
            stats["stopped"] = status
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        if stats["stopped"] is not None:
            log(f"ARRÊT : statut {status} sur {rid} (aucun nouvel essai)")
            break
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(r.model_dump_json() + "\n" for r in refs), "utf-8")
    tmp.replace(path)
    return stats


# --- Met : images via Wikidata (P3634 -> P18) et licence Wikimedia Commons ------------------

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_UA = "lesternowak-research/0.1 (recherche non commerciale)"
_COMMONS_LICENSES = {"cc0": "cc0", "public domain": "public_domain"}


def _http_request(
    url: str, data: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, dict | None]:
    h = {"User-Agent": COMMONS_UA, **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None


def _commons_file_name(img_uri: str) -> str:
    """URI `.../Special:FilePath/<nom>` (valeur P18 de Wikidata) -> nom de fichier décodé."""
    return urllib.parse.unquote(img_uri.rsplit("/", 1)[-1]).replace("_", " ")


def commons_image_url(file_name: str) -> str:
    return (
        "https://commons.wikimedia.org/wiki/Special:FilePath/"
        + urllib.parse.quote(file_name.replace(" ", "_"), safe="")
        + "?width=800"
    )


def fetch_met_images_wikidata(
    ref_ids: list[str],
    cache_dir: Path = Path("data/ref"),
    http: Callable[..., tuple[int, dict | None]] = _http_request,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> dict:
    """Image des objets Met résolus via Wikidata (P3634 -> P18) puis licence Commons.

    Une requête SPARQL POST, puis l'API de Commons par lots de 50 (`LicenseShortName`). Au plus
    1 requête/s, aucun nouvel essai, arrêt à toute réponse hors 200 (statut consigné). Image
    gardée seulement si le référentiel dit `is_public_domain` ET licence Commons CC0 (`cc0`) ou
    « Public domain » (`public_domain`) ; sinon rien ne change. Une image `cc0` venue de l'API
    Met n'est jamais écrasée. Journal par objet : `met-images-wikidata.jsonl`."""
    path = cache_path("met", cache_dir)
    refs = load_cache(path)
    by_id = {r.ref_id: r for r in refs}
    log_path = cache_dir / "met-images-wikidata.jsonl"
    todo = [i for i in dict.fromkeys(ref_ids) if i in by_id]
    stats: dict = {
        "requested": len(todo),
        "found_on_wikidata": 0,
        "licenses": {},
        "kept_cc0": 0,
        "kept_public_domain": 0,
        "not_public_domain_in_met": 0,
        "other_license": 0,
        "requests": 0,
        "stopped": None,
    }
    entries: list[dict] = []
    at = datetime.now(UTC).isoformat(timespec="seconds")
    last = 0.0

    def call(url: str, data: bytes | None = None, headers: dict[str, str] | None = None):
        nonlocal last
        wait = 1.0 - (time.monotonic() - last)
        if last and wait > 0:
            sleep(wait)
        last = time.monotonic()
        stats["requests"] += 1
        status, body = http(url, data=data, headers={"User-Agent": COMMONS_UA, **(headers or {})})
        if status != 200 or body is None:
            stats["stopped"] = status
            log(f"ARRÊT : statut {status} sur {url.split('?')[0]} (aucun nouvel essai)")
            return None
        return body

    found: dict[str, tuple[str, str]] = {}  # ref_id -> (item, fichier)
    if todo:
        values = " ".join(f'"{by_id[i].external_id}"' for i in todo)
        query = (
            f"SELECT ?id ?item ?img WHERE {{ VALUES ?id {{ {values} }} "
            "?item wdt:P3634 ?id ; wdt:P18 ?img . }"
        )
        body = call(
            WIKIDATA_SPARQL,
            data=urllib.parse.urlencode({"query": query, "format": "json"}).encode(),
            headers={
                "Accept": "application/sparql-results+json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        if body is not None:
            for b in body["results"]["bindings"]:
                rid = f"met:{b['id']['value']}"
                if rid in by_id and rid not in found:
                    found[rid] = (b["item"]["value"], _commons_file_name(b["img"]["value"]))
    stats["found_on_wikidata"] = len(found)

    licenses: dict[str, str] = {}
    names = list(dict.fromkeys(f for _, f in found.values()))
    for k in range(0, len(names), 50):
        if stats["stopped"] is not None:
            break
        chunk = names[k : k + 50]
        url = (
            f"{COMMONS_API}?action=query&prop=imageinfo&iiprop=extmetadata&format=json"
            "&titles=" + urllib.parse.quote("|".join("File:" + n for n in chunk), safe="|:")
        )
        body = call(url)
        if body is None:
            break
        pages = (body.get("query") or {}).get("pages") or {}
        for pg in pages.values():
            title = (pg.get("title") or "").removeprefix("File:")
            meta = ((pg.get("imageinfo") or [{}])[0].get("extmetadata")) or {}
            lic = (meta.get("LicenseShortName") or {}).get("value", "")
            licenses[title] = lic

    for rid, (item, fname) in found.items():
        lic = licenses.get(fname)
        r = by_id[rid]
        if lic is not None:
            stats["licenses"][lic] = stats["licenses"].get(lic, 0) + 1
        kept = ""
        if lic is not None:
            mapped = _COMMONS_LICENSES.get(lic.strip().lower())
            if not r.is_public_domain:
                stats["not_public_domain_in_met"] += 1
            elif mapped is None:
                stats["other_license"] += 1
            elif r.image_license == "cc0" and r.image_url:
                kept = "déjà cc0 (API Met), inchangé"
            else:
                r.image_url = commons_image_url(fname)
                r.image_license = mapped  # type: ignore[assignment]
                stats["kept_cc0" if mapped == "cc0" else "kept_public_domain"] += 1
                kept = mapped
        entries.append(
            {
                "ref_id": rid,
                "wikidata_item": item,
                "file": fname,
                "license": lic,
                "kept": kept,
                "at": at,
            }
        )
    if entries:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(r.model_dump_json() + "\n" for r in refs), "utf-8")
    tmp.replace(path)
    return stats


# --- Louvre via Joconde (open data, Licence Ouverte 2.0) -----------------------------------

JOCONDE_CSV = "https://ministere-culture.s3.sbg.io.cloud.ovh.net/POP/joconde.csv"
JOCONDE_PAGE = "https://www.data.gouv.fr/datasets/5b448216a3a729752eb11d6f/"
_LOUVRE_REF = re.compile(
    r"\b(Villot\s+[IVX]+\s+\d+|Suppl\.?\s*Tauzia\s+\d+|Reiset\s+\d+|Cornu\s+\d+)"
)
_INV_PREFIX = re.compile(r"^([A-Za-z]+)\s*(.+)$")


def _joconde_dims(raw: str) -> tuple[float, float] | None:
    """« 41 H ; 52 L » (cm) -> (41, 52)."""
    h = re.search(r"(\d+(?:[.,]\d+)?)\s*H\b", raw)
    w = re.search(r"(\d+(?:[.,]\d+)?)\s*L\b", raw)
    return (_to_float(h.group(1)), _to_float(w.group(1))) if h and w else None


def joconde_to_ref(row: dict[str, str], retrieved_at: str) -> ReferenceArtwork:
    """Fiche Joconde -> référence. Anciens numéros : uniquement ceux écrits tels quels dans
    `Numero_inventaire` (numéros multiples) et les renvois `Villot II 365`, `Suppl. Tauzia 809`
    de `Bibliographie` ; rien n'est inféré."""
    ref = row["Reference"]
    invs = [x.strip() for x in row.get("Numero_inventaire", "").split(";") if x.strip()]
    others = []
    src_inv = f"joconde:{ref}:Numero_inventaire"
    for x in invs[1:]:
        m = _INV_PREFIX.match(x)
        others.append(
            OtherNumber(scheme=m.group(1).upper() if m else "inv", value=x, source=src_inv)
        )
    for m in _LOUVRE_REF.finditer(row.get("Bibliographie", "")):
        label, _, num = m.group(1).rpartition(" ")
        scheme = re.sub(r"[^A-Za-z]", "", label.split()[0] if "Suppl" not in label else "Tauzia")
        others.append(
            OtherNumber(
                scheme=scheme.capitalize(),
                value=num,
                source=f"joconde:{ref}:Bibliographie",
            )
        )
    acq = re.search(r"\d{4}", row.get("Date_d_acquisition", ""))
    return ReferenceArtwork(
        ref_id=f"louvre-joconde:{ref}",
        source="louvre",
        external_id=ref,
        accession_number=invs[0] if invs else "",
        title=row.get("Titre", ""),
        artist=row.get("Auteur", ""),
        date=row.get("Epoque", "") or row.get("Date_creation", ""),
        medium=row.get("Materiaux_techniques", ""),
        dimensions_raw=row.get("Mesures", ""),
        dimensions_cm=_joconde_dims(row.get("Mesures", "")),
        credit_line=row.get("Ancienne_appartenance", ""),  # provenance, pas une « credit line »
        accession_year=int(acq.group(0)) if acq else None,
        department="Département des Peintures",
        collection_url=f"https://pop.culture.gouv.fr/notice/joconde/{ref}",
        image_url="",
        image_license="unknown",  # Joconde ne donne pas d'URL d'image ni de licence d'image
        is_public_domain=False,
        other_numbers=others,
        retrieved_at=retrieved_at,
        source_url=JOCONDE_PAGE,
    )


def build_louvre(
    limit: int = 500, cache_dir: Path = Path("data/ref"), log: Callable[[str], None] = print
) -> dict:
    """Échantillon de peintures du Louvre : lecture en flux du CSV Joconde (une seule requête
    HTTP), arrêt dès `limit` fiches ; le fichier n'est pas conservé."""
    import csv
    import io

    csv.field_size_limit(10**9)
    path = cache_path("louvre", cache_dir)
    done = {r.external_id for r in load_cache(path)}
    req = urllib.request.Request(JOCONDE_CSV, headers={"User-Agent": USER_AGENT})
    n_read = n_new = 0
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=120) as resp:
        text = io.TextIOWrapper(resp, encoding="utf-8", errors="replace", newline="")
        rd = csv.reader(text, delimiter="|")
        header = next(rd)
        for row in rd:
            n_read += 1
            if len(row) != len(header):
                continue
            d = dict(zip(header, row, strict=True))
            if d["Nom_officiel_musee"] != "musée du Louvre" or "peinture" not in d["Domaine"]:
                continue
            if d["Reference"] in done:
                continue
            append_cache(path, joconde_to_ref(d, datetime.now(UTC).isoformat(timespec="seconds")))
            done.add(d["Reference"])
            n_new += 1
            if len(done) >= limit:
                break
    log(f"louvre : {n_new} nouvelles fiches ({len(done)} au total)")
    return {
        "rows_read": n_read,
        "new": n_new,
        "total": len(done),
        "seconds": round(time.monotonic() - t0, 1),
    }


# --- résolveur ------------------------------------------------------------------------------


class LocalAttrs(BaseModel):
    """Attributs lus dans une notice locale (aucun n'est inventé : absent = None)."""

    accession_number: str | None = None
    credit_line: str | None = None
    accession_year: int | None = None
    dimensions_cm: tuple[float, float] | None = None
    # OCR dégradé : parties entières possibles (pouces) par axe, quand la fraction est illisible
    dimension_inch_options: tuple[tuple[int, ...], tuple[int, ...]] | None = None
    dimensions_raw: str | None = None  # converti en cm (pouces compris) si dimensions_cm absent
    other_numbers: list[OtherNumber] = Field(default_factory=list)
    artist: str | None = None


class CandidateSignals(BaseModel):
    ref_id: str
    accession_number: bool = False
    credit_line: float | None = None  # score si >= seuil
    accession_year: bool = False
    dimensions: bool = False
    other_number: bool = False
    artist: float | None = None  # score si >= seuil (appui, jamais signal indépendant)

    def independent(self) -> list[str]:
        # crédit et année d'accession ne sont pas indépendants (la ligne de crédit porte l'année
        # d'entrée) : ils comptent ensemble pour un seul signal.
        out = []
        if self.credit_line is not None or self.accession_year:
            out.append("credit_or_year")
        if self.dimensions:
            out.append("dimensions")
        if self.other_number:
            out.append("other_number")
        return out


class ResolutionResult(BaseModel):
    status: Literal["resolved", "unresolved"]
    evidence: Literal["E0", "E2", "none"] = "none"
    ref_id: str | None = None
    reason: str
    signals: list[CandidateSignals] = Field(default_factory=list)  # candidats en lice
    candidates: list[str] = Field(default_factory=list)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def _norm_acc(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _dims_match(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return abs(a[0] - b[0]) <= DIM_TOLERANCE_CM and abs(a[1] - b[1]) <= DIM_TOLERANCE_CM


def _signals(local: LocalAttrs, ref: ReferenceArtwork) -> CandidateSignals:
    s = CandidateSignals(ref_id=ref.ref_id)
    if local.accession_number and ref.accession_number:
        s.accession_number = _norm_acc(local.accession_number) == _norm_acc(ref.accession_number)
    if local.credit_line and ref.credit_line:
        sc = fuzz.ratio(_norm(local.credit_line), _norm(ref.credit_line)) / 100
        s.credit_line = round(sc, 3) if sc >= CREDIT_THRESHOLD else None
    if local.accession_year and ref.accession_year:
        s.accession_year = local.accession_year == ref.accession_year
    ldims = local.dimensions_cm or (
        parse_dimensions(local.dimensions_raw) if local.dimensions_raw else None
    )
    if ldims and ref.dimensions_cm:
        s.dimensions = _dims_match(ldims, ref.dimensions_cm)
    elif local.dimension_inch_options and ref.dimensions_cm:
        # partie entière en pouces de la fiche (à 0,03 in près) parmi celles lues sur chaque axe
        ho, wo = local.dimension_inch_options
        h, w = (math.floor(v / IN_TO_CM + 0.03) for v in ref.dimensions_cm)
        s.dimensions = h in ho and w in wo
    for n in local.other_numbers:
        if any(
            o.scheme.lower() == n.scheme.lower() and _norm_acc(o.value) == _norm_acc(n.value)
            for o in ref.other_numbers
        ):
            s.other_number = True
    if local.artist and ref.artist:
        sc = fuzz.token_sort_ratio(_norm(local.artist), _norm(ref.artist)) / 100
        s.artist = round(sc, 3) if sc >= ARTIST_THRESHOLD else None
    return s


def resolve(local: LocalAttrs, refs: list[ReferenceArtwork]) -> ResolutionResult:
    """E0 si le numéro d'accession cité est trouvé ; sinon E2 composite ; sinon `unresolved`."""
    sigs = [_signals(local, r) for r in refs]
    # E0
    e0 = [s for s in sigs if s.accession_number]
    if len(e0) == 1:
        return ResolutionResult(
            status="resolved",
            evidence="E0",
            ref_id=e0[0].ref_id,
            reason="numéro d'accession cité et trouvé (candidat unique)",
            signals=e0,
            candidates=[e0[0].ref_id],
        )
    if len(e0) > 1:
        return ResolutionResult(
            status="unresolved",
            reason="numéro d'accession présent dans plusieurs fiches",
            signals=e0,
            candidates=[s.ref_id for s in e0],
        )
    # E2 composite
    multi = [s for s in sigs if len(s.independent()) >= 2]
    if not multi:
        near = [s for s in sigs if s.independent()]
        return ResolutionResult(
            status="unresolved",
            reason="moins de 2 attributs indépendants concordants "
            "(titre et artiste seuls ne suffisent jamais)",
            signals=near,
            candidates=[s.ref_id for s in near],
        )
    if local.artist:
        supported = [s for s in multi if s.artist is not None]
        if not supported:
            return ResolutionResult(
                status="unresolved",
                reason="attributs concordants mais artiste non concordant",
                signals=multi,
                candidates=[s.ref_id for s in multi],
            )
        multi = supported
    else:
        return ResolutionResult(
            status="unresolved",
            reason="aucun artiste local en appui",
            signals=multi,
            candidates=[s.ref_id for s in multi],
        )
    if len(multi) > 1:
        return ResolutionResult(
            status="unresolved",
            reason=f"{len(multi)} candidats restants (unicité requise)",
            signals=multi,
            candidates=[s.ref_id for s in multi],
        )
    return ResolutionResult(
        status="resolved",
        evidence="E2",
        ref_id=multi[0].ref_id,
        reason="E2 composite : " + ", ".join(multi[0].independent()) + " + artiste",
        signals=multi,
        candidates=[multi[0].ref_id],
    )


def iter_cache(source: str, root: Path = Path("data/ref")) -> Iterator[ReferenceArtwork]:
    yield from load_cache(cache_path(source, root))


# --- Art Institute of Chicago (estampes : numéros de catalogue raisonné) ---------------------
# Conditions d'usage et preuves : docs/sources/rights/delteil-meryon-aic.md.

AIC_API = "https://api.artic.edu/api/v1"
AIC_IIIF = "https://www.artic.edu/iiif/2"
AIC_WEB = "https://www.artic.edu/artworks"
AIC_FIELDS = (
    "id,title,artist_title,artist_display,date_display,medium_display,dimensions,credit_line,"
    "main_reference_number,catalogue_display,is_public_domain,image_id,artwork_type_title,"
    "department_title"
)
AIC_USER_AGENT = "lesternowak-research/0.1 (recherche non commerciale)"

# « Delteil 31 VI/IX », « Delteil & Wright 22 », « Bartsch XV.22.1 », « Delteil 1748 I/III »
_CAT_REF = re.compile(
    r"^(?P<cat>[^\d]*?[^\d\s])\s+"
    r"(?P<num>(?:[IVXLC]+\.\d+\.\d+|[IVXLC]+\.\d+|\d+[A-Za-z]?))"
    r"(?:\s+(?P<state>\S.*))?$"
)


def _strip_tags(html: str) -> list[str]:
    parts = re.split(r"</p>|<br\s*/?>|</li>|\n", html or "", flags=re.IGNORECASE)
    out = []
    for part in parts:
        txt = re.sub(r"<[^>]+>", " ", part)
        txt = re.sub(r"&amp;", "&", txt)
        txt = re.sub(r"&nbsp;", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt:
            out.append(txt)
    return out


def parse_catalogue_display(html: str) -> list[dict]:
    """Champ `catalogue_display` (HTML) -> [{catalogue, number, state, raw}].

    Un renvoi par paragraphe. L'état (« VI/IX ») est séparé du numéro et ne fait jamais partie de
    la clé d'œuvre. Les lignes qui ne suivent pas « Catalogue numéro [état] » sont ignorées."""
    out = []
    for line in _strip_tags(html):
        m = _CAT_REF.match(line)
        if m:
            out.append(
                {
                    "catalogue": m["cat"].strip(),
                    "number": m["num"],
                    "state": (m["state"] or "").strip(),
                    "raw": line,
                }
            )
    return out


def aic_to_ref(obj: dict, retrieved_at: str) -> ReferenceArtwork:
    oid = str(obj["id"])
    pd = bool(obj.get("is_public_domain"))
    image_id = obj.get("image_id") or ""
    # image seulement si l'objet porte le drapeau domaine public (CC0 selon les conditions AIC)
    img = f"{AIC_IIIF}/{image_id}/full/843,/0/default.jpg" if (pd and image_id) else ""
    src = f"{AIC_WEB}/{oid}"
    return ReferenceArtwork(
        ref_id=f"aic:{oid}",
        source="aic",
        external_id=oid,
        accession_number=obj.get("main_reference_number") or "",
        title=obj.get("title") or "",
        artist=obj.get("artist_title") or "",
        artist_dates=obj.get("artist_display") or "",
        date=obj.get("date_display") or "",
        medium=obj.get("medium_display") or "",
        dimensions_raw=obj.get("dimensions") or "",
        credit_line=obj.get("credit_line") or "",
        department=obj.get("department_title") or "",
        collection_url=src,
        image_url=img,
        image_license="cc0" if img else "unknown",
        is_public_domain=pd,
        object_type=obj.get("artwork_type_title") or "",
        catalogue_display=obj.get("catalogue_display") or "",
        other_numbers=[
            OtherNumber(scheme=c["catalogue"], value=c["number"], source=src, state=c["state"])
            for c in parse_catalogue_display(obj.get("catalogue_display") or "")
        ],
        retrieved_at=retrieved_at,
        source_url=f"{AIC_API}/artworks/{oid}",
    )


def _slug(s: str) -> str:
    return _norm(s).replace(" ", "-")


AIC_DUMP_URL = "https://artic-api-data.s3.amazonaws.com/artic-api-data.tar.bz2"


def fetch_aic_dump(path: Path, log: Callable[[str], None] = print) -> dict:
    """Télécharge le dump officiel hebdomadaire (voie recommandée par l'AIC pour les lots larges,
    et repli quand l'API répond 403). Une seule requête ; jamais extrait sur disque."""
    import hashlib

    if path.exists():
        return {"path": str(path), "downloaded": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(AIC_DUMP_URL, headers={"User-Agent": AIC_USER_AGENT})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=600) as resp, path.open("wb") as fh:
        while chunk := resp.read(1 << 20):
            h.update(chunk)
            fh.write(chunk)
    log(f"dump AIC : {path.stat().st_size} octets, sha256 {h.hexdigest()}")
    return {"path": str(path), "downloaded": True, "sha256": h.hexdigest()}


def iter_aic_dump(path: Path, must_contain: tuple[bytes, ...]) -> Iterator[dict]:
    """Objets `artworks` du dump (archive lue en flux, jamais extraite : données non fiables) dont
    le JSON brut contient tous les jetons demandés."""
    import tarfile

    # un jeton accentué peut figurer en UTF-8 brut ou échappé en JSON : chercher les deux formes
    variants = [
        (tok, json.dumps(tok.decode("utf-8"), ensure_ascii=True)[1:-1].encode("ascii"))
        for tok in must_contain
    ]
    with tarfile.open(path, "r|bz2") as tar:
        for m in tar:
            if not (m.isfile() and "/json/artworks/" in m.name and m.name.endswith(".json")):
                continue
            fh = tar.extractfile(m)
            raw = fh.read() if fh else b""
            if all(tok in raw or esc in raw for tok, esc in variants):
                yield json.loads(raw)


def build_aic(
    catalogue: str,
    artist: str,
    cache_dir: Path = Path("data/ref"),
    client: PoliteClient | None = None,
    log: Callable[[str], None] = print,
    page_size: int = 100,
    max_pages: int = 20,
    dump: Path | None = None,
) -> dict:
    """Estampes AIC d'un artiste citées dans un catalogue (`catalogue_display`), toutes
    épreuves, domaine public ou non. Écrit `data/ref/aic-<artiste>.jsonl` (réécrit en entier).
    Au plus 1 requête/s ; 403 = arrêt (statut), 429 = `Retry-After` respecté."""
    client = client or PoliteClient(
        max_per_sec=1.0, max_retries=3, headers={"AIC-User-Agent": AIC_USER_AGENT}
    )
    client.min_interval = max(client.min_interval, 1.0)
    path = cache_path(f"aic-{_slug(artist)}", cache_dir)
    t0 = time.monotonic()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    refs: list[ReferenceArtwork] = []
    total = None
    if dump is not None:
        tok = _norm(artist)
        for obj in iter_aic_dump(dump, (artist.encode(), catalogue.encode())):
            if (
                tok in _norm(obj.get("artist_title") or "")
                and catalogue.lower() in (obj.get("catalogue_display") or "").lower()
            ):
                refs.append(aic_to_ref(obj, now))
        refs.sort(key=lambda r: int(r.external_id))
        total = len(refs)
    for page in range(1, max_pages + 1 if dump is None else 0):
        body = {
            "query": {
                "bool": {
                    "must": [
                        {"match_phrase": {"catalogue_display": catalogue}},
                        {"match_phrase": {"artist_title": artist}},
                    ]
                }
            },
            "fields": AIC_FIELDS.split(","),
            "limit": page_size,
            "page": page,
        }
        resp = client.get_json(f"{AIC_API}/artworks/search", body=body)
        if resp is None:
            break
        total = resp.get("pagination", {}).get("total", 0)
        data = resp.get("data", [])
        refs.extend(aic_to_ref(o, now) for o in data)
        log(f"aic/{artist}/{catalogue} : page {page}, {len(refs)}/{total}")
        if not data or len(refs) >= (total or 0):
            break
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(r.model_dump_json() + "\n" for r in refs), "utf-8")
    cited = [r for r in refs if any(n.scheme.lower() == catalogue.lower() for n in r.other_numbers)]
    return {
        "source": "aic",
        "catalogue": catalogue,
        "artist": artist,
        "total_reported": total,
        "fetched": len(refs),
        "with_catalogue_number": len(cited),
        "public_domain": sum(r.is_public_domain for r in refs),
        "with_image": sum(bool(r.image_url) for r in refs),
        "requests": client.requests,
        "source_route": "api" if dump is None else f"dump:{dump.name}",
        "out": str(path),
        "seconds": round(time.monotonic() - t0, 1),
    }


# --- résolution E0 des estampes : (catalogue, artiste, numéro) -------------------------------


def print_key(number: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", number.lower())


def resolve_print(
    catalogue: str, artist_token: str, number: str, refs: list[ReferenceArtwork]
) -> dict:
    """Notice de catalogue d'estampes -> objets du référentiel citant le même (catalogue, numéro)
    pour le même artiste.

    Règle (E0, clé = catalogue exact + artiste + numéro ; l'état n'entre pas dans la clé) :
    - un seul objet : `resolved` ;
    - plusieurs objets (épreuves ou états d'une même estampe) : `ambiguous`, tous gardés,
      aucun choisi ;
    - aucun : `unresolved`.
    « Delteil & Wright n » est un autre catalogue (nom exact comparé) : jamais pris pour
    « Delteil n ».
    """
    cat, tok, key = catalogue.lower().strip(), _norm(artist_token), print_key(number)
    hits = []
    for r in refs:
        if tok not in _norm(r.artist):
            continue
        states = [
            n.state
            for n in r.other_numbers
            if n.scheme.lower().strip() == cat and print_key(n.value) == key
        ]
        if states:
            hits.append((r, states))
    cands = [r.ref_id for r, _ in hits]
    states = {r.ref_id: sorted(set(s)) for r, s in hits}
    if len(hits) == 1:
        return {
            "status": "resolved",
            "candidates": cands,
            "states": states,
            "reason": f"E0 : « {catalogue} {number} » + artiste « {artist_token} » : objet unique",
        }
    if len(hits) > 1:
        return {
            "status": "ambiguous",
            "candidates": cands,
            "states": states,
            "reason": (
                f"[candidats multiples] « {catalogue} {number} » cité par {len(hits)} objets "
                "(épreuves ou états d'une même estampe) ; tous gardés, aucun choisi"
            ),
        }
    return {
        "status": "unresolved",
        "candidates": [],
        "states": {},
        "reason": f"[aucun objet] « {catalogue} {number} » absent du référentiel pour cet artiste",
    }
