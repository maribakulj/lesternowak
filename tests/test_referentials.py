# ruff: noqa: RUF001
"""Tests hors ligne du référentiel d'œuvres et du résolveur E0 / E2 (lot C2)."""

import json
from pathlib import Path

import pytest

from lesternowak.referentials import (
    LocalAttrs,
    OtherNumber,
    ReferenceArtwork,
    append_cache,
    joconde_to_ref,
    load_cache,
    met_to_ref,
    parse_dimensions,
    resolve,
)

FIX = Path(__file__).parent / "fixtures" / "met_objects.json"


@pytest.fixture
def refs() -> list[ReferenceArtwork]:
    return [met_to_ref(o, "2026-11-17T00:00:00+00:00") for o in json.loads(FIX.read_text())]


def test_parse_dimensions_cm_and_inches():
    assert parse_dimensions("28 13/16 × 36 3/4 in. (73.2 × 93.4 cm)") == (73.2, 93.4)
    h, w = parse_dimensions("H. 28 1/2 in.; W. 36 in.")
    assert (round(h, 1), round(w, 1)) == (72.4, 91.4)
    h, w = parse_dimensions("29 x 37 in.")
    assert (round(h, 1), round(w, 1)) == (73.7, 94.0)
    assert parse_dimensions("Diameter 114 in.") is None
    assert parse_dimensions("") is None


def test_met_mapping_image_only_if_public_domain(refs):
    r = refs[0]
    assert r.ref_id == "met:436535" and r.accession_year == 1993
    assert r.image_license == "cc0" and r.image_url.endswith("DP-42549-001.jpg")
    obj = json.loads(FIX.read_text())[0] | {"isPublicDomain": False}
    r2 = met_to_ref(obj, "x")
    assert r2.image_url == "" and r2.image_license == "restricted"


def test_cache_incremental(tmp_path, refs):
    p = tmp_path / "ref" / "met.jsonl"
    append_cache(p, refs[0])
    append_cache(p, refs[1])
    assert [r.ref_id for r in load_cache(p)] == ["met:436535", "met:437793"]


def test_e0_accession_number(refs):
    res = resolve(LocalAttrs(accession_number="1993.132"), refs)
    assert (res.status, res.evidence, res.ref_id) == ("resolved", "E0", "met:436535")
    assert resolve(LocalAttrs(accession_number="99.99"), refs).status == "unresolved"


def test_e2_composite_unique(refs):
    local = LocalAttrs(
        credit_line="Purchase, Annenberg Foundation Gift, 1993",
        dimensions_raw="H. 28 3/4 in.; W. 36 3/4 in.",
        artist="Vincent van Gogh",
    )
    res = resolve(local, refs)
    assert (res.status, res.evidence, res.ref_id) == ("resolved", "E2", "met:436535")
    assert set(res.signals[0].independent()) >= {"credit_or_year", "dimensions"}


def test_e2_refused_with_two_candidates(refs):
    local = LocalAttrs(
        credit_line="Bequest of Grace Rainey Rogers, 1943",
        accession_year=1943,
        dimensions_cm=(370.8, 147.0),
        artist="Giovanni Battista Tiepolo",
    )
    res = resolve(local, refs)
    assert res.status == "unresolved"
    assert sorted(res.candidates) == ["met:437793", "met:437797"]
    assert "2 candidats" in res.reason


def test_refused_on_title_or_artist_alone(refs):
    res = resolve(LocalAttrs(artist="Vincent van Gogh"), refs)
    assert res.status == "unresolved"
    res = resolve(LocalAttrs(artist="Vincent van Gogh", accession_year=1993), refs)
    assert res.status == "unresolved"  # un seul attribut indépendant


def test_old_number_counts_as_independent_signal(refs):
    refs[0].other_numbers = [OtherNumber(scheme="Villot", value="365", source="test")]
    local = LocalAttrs(
        other_numbers=[OtherNumber(scheme="Villot", value="365", source="notice")],
        accession_year=1993,
        artist="Vincent van Gogh",
    )
    assert resolve(local, refs).ref_id == "met:436535"


def test_joconde_mapping():
    row = {
        "Reference": "000PE000050",
        "Numero_inventaire": "MV 3678 ; INV 3229 ; MR 1576",
        "Titre": "Le dessert",
        "Auteur": "BAUGIN Lubin",
        "Mesures": "41 H ; 52 L",
        "Date_d_acquisition": "1954",
        "Bibliographie": "Cat. ; Villot II 365 ; Suppl. Tauzia 809",
    }
    r = joconde_to_ref(row, "x")
    assert r.accession_number == "MV 3678" and r.dimensions_cm == (41.0, 52.0)
    assert {(o.scheme, o.value) for o in r.other_numbers} >= {
        ("INV", "INV 3229"),
        ("MR", "MR 1576"),
        ("Villot", "365"),
        ("Tauzia", "809"),
    }


def test_credit_and_year_count_as_one_signal(refs):
    local = LocalAttrs(
        credit_line="Purchase, Annenberg Foundation Gift, 1993",
        accession_year=1993,
        artist="Vincent van Gogh",
    )
    res = resolve(local, refs)
    assert res.status == "unresolved" and not res.ref_id
    assert res.signals[0].independent() == ["credit_or_year"]


# --- export officiel MetObjects.csv (voie en volume) et ref-images ---------------------------

CSV_FIX = Path(__file__).parent / "fixtures" / "met_objects.csv"


class _FakeResp:
    def __init__(self, data: bytes):
        self._data = data
        self.headers = {"ETag": '"x"', "Last-Modified": "Mon"}
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        out, self._data = self._data[:n], self._data[n:]
        return out

    def close(self):
        self.closed = True


def _build_csv(tmp_path, data: bytes, **kw):
    from lesternowak.referentials import build_met_csv

    return build_met_csv(
        cache_dir=tmp_path, open_url=lambda _r: _FakeResp(data), log=lambda _m: None, **kw
    )


def test_met_csv_filters_departments_and_hashes(tmp_path):
    import hashlib

    data = CSV_FIX.read_bytes()
    stats = _build_csv(tmp_path, data)
    assert stats["rows_read"] == 4 and stats["kept"] == 3
    assert stats["sha256"] == hashlib.sha256(data).hexdigest() and stats["bytes"] == len(data)
    refs = load_cache(tmp_path / "met.jsonl")
    assert {r.department for r in refs} == {
        "European Paintings",
        "Egyptian Art",
        "Greek and Roman Art",
    }
    assert not (tmp_path / "met.jsonl.tmp").exists()
    only = _build_csv(tmp_path, data, departments=["European Paintings"])
    assert only["kept"] == 1


def test_met_csv_same_schema_as_api(tmp_path):
    _build_csv(tmp_path, CSV_FIX.read_bytes())
    r = next(x for x in load_cache(tmp_path / "met.jsonl") if x.external_id == "435601")
    assert r.ref_id == "met:435601" and r.source == "met"
    assert r.accession_number == "32.100.94" and r.title == "Madonna and Child"
    assert r.artist == "Ercole Banci" and r.dimensions_cm == (38.7, 31.4)
    assert r.credit_line.endswith("1931") and r.accession_year == 1932
    assert r.is_public_domain and r.image_url == "" and r.image_license == "unknown"
    assert r.collection_url == "https://www.metmuseum.org/art/collection/search/435601"
    # mêmes clés que la voie API
    api = met_to_ref(json.loads(FIX.read_text())[0], "t")
    assert set(r.model_dump()) == set(api.model_dump())


def test_met_csv_refuses_lfs_pointer(tmp_path):
    ptr = b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 341328767\n"
    with pytest.raises(RuntimeError, match="LFS"):
        _build_csv(tmp_path, ptr)
    assert not (tmp_path / "met.jsonl").exists()


def test_csv_lines_keep_multiline_fields():
    import csv

    from lesternowak.referentials import _csv_text_lines

    raw = '﻿a,b\n1,"x\ny"\n2,z'.encode()
    chunks = (raw[i : i + 3] for i in range(0, len(raw), 3))
    assert list(csv.reader(_csv_text_lines(chunks))) == [["a", "b"], ["1", "x\ny"], ["2", "z"]]


def test_ref_images_stops_at_first_403(tmp_path):
    from lesternowak.referentials import fetch_met_images

    _build_csv(tmp_path, CSV_FIX.read_bytes())
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            return 200, {
                "isPublicDomain": True,
                "primaryImage": "https://images.metmuseum.org/a.jpg",
            }
        return 403, None

    ids = ["met:435601", "met:329767", "met:239584"]
    stats = fetch_met_images(
        ids, cache_dir=tmp_path, fetch=fetch, sleep=lambda _s: None, log=lambda _m: None
    )
    assert stats["stopped"] == 403 and stats["requests"] == 2 and stats["updated"] == 1
    assert len(calls) == 2  # aucun nouvel essai, aucune troisième requête
    refs = {r.ref_id: r for r in load_cache(tmp_path / "met.jsonl")}
    assert refs["met:435601"].image_license == "cc0" and refs["met:329767"].image_url == ""
    status = [
        json.loads(x) for x in (tmp_path / "met-images-status.jsonl").read_text().splitlines()
    ]
    assert [s["status"] for s in status] == [200, 403]
    # reprise : l'objet 200 est sauté, le 403 est de nouveau demandé seulement sur ordre explicite
    calls.clear()
    stats = fetch_met_images(
        ids, cache_dir=tmp_path, fetch=fetch, sleep=lambda _s: None, log=lambda _m: None
    )
    assert "met:435601" not in " ".join(calls) and "/435601" not in " ".join(calls)


def test_resolved_met_ids(tmp_path):
    from lesternowak.referentials import resolved_met_ids

    (tmp_path / "artworks.jsonl").write_text(
        json.dumps({"resolution": {"status": "resolved"}, "external_ids": [{"ref_id": "met:1"}]})
        + "\n"
        + json.dumps(
            {"resolution": {"status": "unresolved"}, "external_ids": [{"ref_id": "met:2"}]}
        )
        + "\n"
        + json.dumps({"external_ids": [{"ref_id": "aic:3"}]})
        + "\n"
    )
    assert resolved_met_ids([tmp_path]) == ["met:1"]
