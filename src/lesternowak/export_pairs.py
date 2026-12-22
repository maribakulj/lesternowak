"""Lot I6 : export du jeu de paires image + texte à partir de tranches déjà construites.

Aucun réseau, aucun texte produit : les passages sont recopiés des spans et revérifiés contre le
djvu.xml en cache. Une paire n'est exportée que si elle est proposée (ni `unresolved` ni jugée
`no`) ou rattachée par
une liste fermée sur laquelle deux lecteurs modèles s'accordent (`model_suggested_closed_list`,
suggestion et non preuve directe), a des passages, et si `tdm` est `allow` pour le texte et pour
l'image. Les droits sont les plus restrictifs entre la tranche et la fiche d'inventaire actuelle.
`link_status` ne vaut jamais `validated`.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml

from lesternowak import export
from lesternowak import passage_triage as triage
from lesternowak.getty_quire import git_version
from lesternowak.ia_djvu import TEXT_ACTIONS, parse_djvu
from lesternowak.ia_numbered import IMAGE_ACTIONS
from lesternowak.models import (
    ArtworkRef,
    Decision,
    Evidence,
    ImagePair,
    Link,
    LinkStatus,
    RightsDecision,
    Run,
    Span,
)

MODEL_STATUS = {
    "yes": "model_suggested_yes",
    "no": "model_suggested_no",
    "unresolved": "model_unresolved",
}
CLOSED_LIST_STATUS = "model_suggested_closed_list"
CLOSED_LIST = "closed_list_by_plate_order"
EXCLUSIONS = (
    "unresolved",
    "judged_no",
    "no_passage",
    "text_tdm_not_allow",
    "image_tdm_not_allow",
)


class ExportError(ValueError):
    pass


# --- verdicts ------------------------------------------------------------------------------------


def read_verdicts(paths: list[Path]) -> tuple[dict[tuple[str, str], str], list[dict]]:
    """Verdicts des paires réelles par (paire, œuvre montrée) et mesure de chaque fichier.

    Les pièges et les lignes sans `pair_id` ou `kind` (tri des passages, liste fermée) ne portent
    aucun verdict."""
    seen: dict[tuple[str, str], set[str]] = {}
    measures = []
    for path in paths:
        rows = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]
        rows = [r for r in rows if "pair_id" in r and "kind" in r]
        if not rows:
            continue
        real = [r for r in rows if r["kind"] == "real"]
        decoys = [r for r in rows if r["kind"] == "decoy"]
        for r in real:
            if r["verdict"] not in MODEL_STATUS:
                raise ExportError(f"{path} : verdict inconnu : {r['verdict']!r}")
            seen.setdefault((r["pair_id"], r["shown_artwork"]), set()).add(r["verdict"])
        measures.append(
            {
                "file": path.name,
                "pair_ids": sorted(r["pair_id"] for r in real),
                "real": len(real),
                "verdicts": dict(Counter(r["verdict"] for r in real)),
                "decoys": len(decoys),
                "decoys_caught": [
                    sum(r["reader_a"] == "no" for r in decoys),
                    sum(r["reader_b"] == "no" for r in decoys),
                ],
            }
        )
    # deux fichiers en désaccord sur la même paire : non tranché
    return {k: v.pop() if len(v) == 1 else "unresolved" for k, v in seen.items()}, measures


def read_closed_lists(paths: list[Path]) -> dict[str, dict]:
    """Décisions de liste fermée par paire. `chosen_artwork` n'est retenu que si les deux lecteurs
    donnent le même numéro, pris dans les candidates ; deux fichiers qui choisissent autrement
    annulent le choix."""
    out: dict[str, dict] = {}
    for path in paths:
        for r in (json.loads(x) for x in path.read_text("utf-8").splitlines() if x):
            if r.get("mechanism") != CLOSED_LIST:
                raise ExportError(f"{path} : mécanisme inconnu : {r.get('mechanism')!r}")
            chosen, a = r.get("chosen_artwork"), r.get("reader_a")
            if r.get("verdict") == "model_suggested":
                if not chosen or a != r.get("reader_b") or a not in r.get("candidates", []):
                    raise ExportError(
                        f"{path} : {r.get('pair_id')} : choix sans accord des deux lecteurs "
                        "sur une candidate"
                    )
            elif r.get("verdict") == "unresolved" and not chosen:
                pass
            else:
                raise ExportError(
                    f"{path} : {r.get('pair_id')} : verdict incohérent : {r.get('verdict')!r}"
                )
            row = r | {"file": path.name}
            prev = out.setdefault(r["pair_id"], row)
            if prev["chosen_artwork"] != chosen:
                out[r["pair_id"]] = prev | {"chosen_artwork": None, "verdict": "unresolved"}
    return out


def _apply_closed_list(vol: dict, pair: ImagePair, row: dict) -> ImagePair:
    """La paire avec l'œuvre choisie et les passages que sa notice lie directement."""
    art = vol["artworks"].get(row["chosen_artwork"])
    if art is None or art.catalogue_number != row["reader_a"]:
        raise ExportError(
            f"{vol['id']} : {pair.id} : l'œuvre choisie n'est pas la notice {row['reader_a']} "
            "de cette tranche"
        )
    span_ids = [
        lk.span_id
        for lk in vol["links"]
        if lk.artwork_id == art.id and lk.status == LinkStatus.machine_proposed
    ]
    return pair.model_copy(
        update={
            "artwork_id": art.id,
            "span_ids": span_ids,
            "passages": [triage.classify(vol["spans"][i], vol["triage"]) for i in span_ids],
            "evidence": Evidence(
                mechanism=CLOSED_LIST,
                quoted_heading=pair.figure.caption,
                explanation="numéro non établi par la règle ; deux lecteurs modèles choisissent "
                "la même notice parmi les candidates que laisse l'ordre des planches ; "
                "suggestion, non vérifiée par une personne",
            ),
            "status": LinkStatus.model_suggested,
        }
    )


# --- droits --------------------------------------------------------------------------------------


def merge_rights(
    asset: str, actions: tuple[str, ...], recorded: list[RightsDecision], block: dict
) -> dict[str, dict]:
    """Droits par action : la tranche et la fiche actuelle doivent dire `allow` toutes les deux.

    Une tranche construite avant une rétrogradation de la fiche ne garde pas son `allow`."""
    sheet_ok = str(block.get("pd_status")).lower() in ("true", "yes") and bool(
        block.get("pd_basis")
    )
    by_action = {r.action: r for r in recorded if r.asset == asset}
    out = {}
    for action in actions:
        r = by_action.get(action)
        if r is None:
            decision, basis, url = Decision.unknown, "aucune décision dans la tranche", ""
        elif r.decision == Decision.allow and not sheet_ok:
            decision, url = Decision.unknown, block.get("evidence_url", r.evidence_url)
            basis = "la fiche d'inventaire actuelle n'établit pas ce droit : " + str(
                block.get("pd_status_note") or "statut non établi"
            )
        else:
            decision, basis, url = r.decision, r.basis, r.evidence_url
        out[action] = {"decision": decision.value, "basis": basis, "evidence_url": url}
    return out


# --- tranches ------------------------------------------------------------------------------------


def _load_volume(slice_dir: Path, cache: Path, root: Path) -> dict:
    pairs = export.read_jsonl(slice_dir / "pairs.jsonl", ImagePair)
    if not pairs:
        raise ExportError(f"{slice_dir / 'pairs.jsonl'} absent ou vide : lancer d'abord pairs")
    runs = {r.id: r for r in export.read_jsonl(slice_dir / "pairs_runs.jsonl", Run)}
    if missing := {p.run_id for p in pairs} - set(runs):
        raise ExportError(f"{slice_dir} : run absent de pairs_runs.jsonl : {sorted(missing)}")
    run = runs[pairs[0].run_id]
    cfg_path = root / "config" / "catalogues" / f"{run.params['catalogue']}.yaml"
    cfg = yaml.safe_load(cfg_path.read_text("utf-8"))
    data = yaml.safe_load((root / cfg["rights_sheet"]).read_text("utf-8"))
    rights_id = cfg.get("rights_id", cfg["id"])
    sheets = data["volumes"] if isinstance(data, dict) else data
    sheet = next((s for s in sheets if s.get("id") == rights_id), None)
    if sheet is None:
        raise ExportError(f"fiche de droits introuvable : {rights_id}")
    djvu_path = cache / cfg["identifier"] / "djvu.xml"
    if not djvu_path.exists():
        raise ExportError(f"{djvu_path} absent : les citations ne peuvent pas être vérifiées")
    body = djvu_path.read_bytes()
    if hashlib.sha256(body).hexdigest() != run.params.get("djvu_sha256"):
        raise ExportError(f"{djvu_path} diffère du fichier utilisé par le run {run.id}")
    return {
        "id": cfg["id"],
        "dir": slice_dir,
        "pairs": pairs,
        "runs": runs,
        "sheet": sheet,
        "pages": parse_djvu(body),
        "artworks": {a.id: a for a in export.read_jsonl(slice_dir / "artworks.jsonl", ArtworkRef)},
        "spans": {s.id: s for s in export.read_jsonl(slice_dir / "spans.jsonl", Span)},
        "text_rights": export.read_jsonl(slice_dir / "rights.jsonl", RightsDecision),
        "links": export.read_jsonl(slice_dir / "links.jsonl", Link),
        "triage": triage.load_rules(cfg.get("passage_triage")),
    }


def _passage(vol: dict, span_id: str, category: str) -> dict:
    sp = vol["spans"][span_id]
    if not sp.page_refs:
        raise ExportError(f"{vol['id']} : {span_id} sans page source")
    ref = sp.page_refs[0]
    if vol["pages"][ref.view - 1].text[sp.char_start : sp.char_end] != sp.text:
        raise ExportError(f"{vol['id']} : {span_id} ne correspond pas au texte extrait")
    return {
        "span_id": sp.id,
        "text": sp.text,
        "text_fidelity": sp.text_fidelity,
        "quality_flag": sp.quality_flag,
        "category": category,
        "view": ref.view,
        "page_label": ref.page_label,
        "char_start": sp.char_start,
        "char_end": sp.char_end,
    }


def _record(vol: dict, pair: ImagePair, status: str, rights: dict, commit: str) -> dict:
    art = vol["artworks"][pair.artwork_id]  # type: ignore[index]
    categories = {t.span_id: t.category for t in pair.passages}
    sheet, fig = vol["sheet"], pair.figure
    return {
        "pair_id": pair.id,
        "image": {
            "path": f"images/{pair.id}{Path(fig.local_path).suffix}",
            "source_url": fig.source_image_url,
            "viewer_url": fig.viewer_url,
            "view": fig.view,
            "bbox": list(fig.bbox),
            "caption": fig.caption,
        },
        "artwork": {
            "local_id": art.artwork_local_id,
            "number": art.catalogue_number,
            "title": art.title,
            "artist": art.artist_heading,
            "volume": {
                "id": vol["id"],
                "title": sheet["title"],
                "creator": sheet["creator"],
                "date": sheet["date"],
                "url": sheet["url"],
            },
            "flags": art.flags,
        },
        "passages": [_passage(vol, i, categories.get(i, "unclassified")) for i in pair.span_ids],
        "evidence": pair.evidence.model_dump(),
        "link_status": status,
        "rights": rights,
        "versions": {
            "pairs_run_id": pair.run_id,
            "pairs_code_version": vol["runs"][pair.run_id].code_version,
            "export_code_version": commit,
        },
    }


def _commit() -> str:
    version = git_version()
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        dirty = ""
    return version + ("-dirty" if dirty else "")


# --- export --------------------------------------------------------------------------------------


def export_pairs(
    slices: list[Path],
    verdict_files: list[Path],
    out: Path,
    cache: Path = Path("data/raw/ia"),
    root: Path = Path("."),
    closed_list_files: list[Path] | None = None,
) -> dict:
    if len({s.resolve() for s in slices}) != len(slices):
        raise ExportError("la même tranche est donnée deux fois")
    if any(out.resolve() == s.resolve() for s in slices):
        raise ExportError("--out ne peut pas être une tranche")
    verdicts, measures = read_verdicts(verdict_files)
    closed = read_closed_lists(closed_list_files or [])
    used: set[str] = set()
    commit = _commit()
    records: list[dict] = []
    copies: list[tuple[Path, str]] = []
    volumes = []
    for slice_dir in slices:
        vol = _load_volume(slice_dir, cache, root)
        excluded: Counter[str] = Counter()
        statuses: Counter[str] = Counter()
        rights_by_asset: dict[str, dict] = {}
        for p in vol["pairs"]:
            choice = closed.get(p.id)
            applied = None
            if choice:
                used.add(p.id)
                # une preuve directe de la tranche n'est jamais remplacée
                if p.status == LinkStatus.unresolved and choice["chosen_artwork"]:
                    p, applied = _apply_closed_list(vol, p, choice), choice
            verdict = verdicts.get((p.id, p.artwork_id or ""))
            status = MODEL_STATUS.get(verdict or "", "machine_proposed")
            if applied:
                status = CLOSED_LIST_STATUS
            rights = {
                "text": merge_rights("text", TEXT_ACTIONS, vol["text_rights"], vol["sheet"]),
                "image": merge_rights(
                    "images", IMAGE_ACTIONS, p.rights, vol["sheet"].get("book_images") or {}
                ),
            }
            rights_by_asset.update(rights)
            if not (applied or p.status == LinkStatus.machine_proposed) or not p.artwork_id:
                excluded["unresolved"] += 1
            elif verdict == "no":
                excluded["judged_no"] += 1
            elif not p.span_ids:
                excluded["no_passage"] += 1
            elif rights["text"]["tdm"]["decision"] != "allow":
                excluded["text_tdm_not_allow"] += 1
            elif rights["image"]["tdm"]["decision"] != "allow":
                excluded["image_tdm_not_allow"] += 1
            else:
                rec = _record(vol, p, status, rights, commit)
                if applied:
                    keys = ("candidates", "reader_a", "reader_b", "file")
                    rec["evidence"] |= {k: applied[k] for k in keys}
                records.append(rec)
                source = slice_dir / p.figure.local_path
                if not source.is_file():
                    raise ExportError(f"découpe absente : {source}")
                copies.append((source, rec["image"]["path"]))
                statuses[status] += 1
        ids = {p.id for p in vol["pairs"]}
        rows = [closed[i] for i in ids & set(closed)]
        volumes.append(
            {
                "id": vol["id"],
                "sheet": vol["sheet"],
                "rights": rights_by_asset,
                "pairs_in_slice": len(vol["pairs"]),
                "exported": sum(statuses.values()),
                "link_status": dict(statuses),
                "excluded": {k: excluded[k] for k in EXCLUSIONS},
                "measures": [m for m in measures if ids.intersection(m["pair_ids"])],
                "closed_list": {
                    "read": len(rows),
                    "agreed": sum(bool(r["chosen_artwork"]) for r in rows),
                },
            }
        )
    if unused := sorted(set(closed) - used):
        raise ExportError(f"liste fermée : paires absentes des tranches : {unused[:5]}")
    if len({r["pair_id"] for r in records}) != len(records):
        raise ExportError("identifiant de paire en double entre les tranches")

    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.glob("pair_*"):
        old.unlink()
    for source, rel in copies:
        shutil.copyfile(source, out / rel)
    (out / "pairs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), "utf-8"
    )
    report = {
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "export_code_version": commit,
        "exported": len(records),
        "excluded": {k: sum(v["excluded"][k] for v in volumes) for k in EXCLUSIONS},
        "volumes": [
            {k: v for k, v in vol.items() if k not in ("sheet", "rights", "measures")}
            for vol in volumes
        ],
    }
    export.dump_json(out / "export_report.json", report)
    (out / "DATA_CARD.md").write_text(data_card(volumes, report), "utf-8")
    return report


# --- fiche descriptive ---------------------------------------------------------------------------


def _measure_line(m: dict) -> str:
    v = m["verdicts"]
    decided = v.get("yes", 0) + v.get("no", 0)
    a, b = m["decoys_caught"]
    return (
        f"- `{m['file']}` : {m['real']} paires réelles lues, {v.get('yes', 0)} justes, "
        f"{v.get('no', 0)} fausse(s), {v.get('unresolved', 0)} non tranchées "
        f"(justes parmi les tranchées : {v.get('yes', 0)}/{decided}) ; pièges repérés "
        f"{a}/{m['decoys']} et {b}/{m['decoys']}."
    )


def data_card(volumes: list[dict], report: dict) -> str:
    lines = [
        "# Paires image d'une œuvre + texte qui en parle",
        "",
        f"Export du {report['exported_at']}, code `{report['export_code_version']}`. "
        f"**{report['exported']} paires.** Aucune n'est `validated` : aucune personne ne les a "
        "vérifiées.",
        "",
        "Fichiers : `pairs.jsonl` (une paire par ligne), `images/` (découpes des pages), "
        "`export_report.json` (paires écartées, par motif).",
        "",
        "`link_status` : `machine_proposed` (règle de mise en page, non lue par un modèle) ; "
        "`model_suggested_yes` (deux lecteurs Opus d'accord) ; `model_unresolved` (désaccord, "
        "doute ou lecteur écarté). Les paires `model_suggested_no` sont écartées.",
        "",
        "`model_suggested_closed_list` : la règle n'a pas établi la notice ; deux lecteurs Opus "
        "ont choisi la même parmi les candidates que laisse l'ordre des planches (voir "
        "`evidence`). **Suggestion de modèle, pas une preuve directe**, sans pièges dans ce lot.",
        "",
        "## Volumes",
    ]
    for v in volumes:
        s = v["sheet"]
        excluded = ", ".join(f"{k} {n}" for k, n in v["excluded"].items() if n) or "aucune"
        statuses = ", ".join(f"{k} {n}" for k, n in sorted(v["link_status"].items())) or "aucun"
        lines += [
            "",
            f"### {s['title']} (`{v['id']}`)",
            "",
            f"- Source : {s['creator']}, {s['date']}, <{s['url']}>",
            f"- Paires exportées : **{v['exported']}** sur {v['pairs_in_slice']} images de la "
            f"tranche ; statuts : {statuses}.",
            f"- Écartées : {excluded}.",
        ]
        lines += ["", "Qualité, **jugement de modèle, pas un gold** :", ""]
        lines += [_measure_line(m) for m in v["measures"]] or [
            "- aucune vérification par lecteurs pour ce volume (volume de mise au point)."
        ]
        if (c := v.get("closed_list", {})) and c["read"]:
            lines.append(
                f"- liste fermée : {c['read']} images soumises, {c['agreed']} avec accord des "
                "deux lecteurs, les autres restent `unresolved`."
            )
        lines += ["", "Droits (`tdm` conditionne l'export) et leurs bases :", ""]
        for asset, label in (("text", "Texte"), ("image", "Image")):
            actions = v["rights"].get(asset, {})
            decisions = ", ".join(f"{a} `{d['decision']}`" for a, d in actions.items())
            tdm = actions.get("tdm", {})
            lines.append(
                f"- {label} : {decisions}. Base : {tdm.get('basis', '')} "
                f"(<{tdm.get('evidence_url', '')}>)"
            )
    lines += [
        "",
        "Ces décisions ne sont pas un avis juridique.",
        "",
        "## Limites connues",
        "",
        "- Les mesures portent sur les paires lues au moment de la vérification, parfois un "
        "échantillon, et avant d'éventuelles corrections de règles. Corot : test sur volume jamais "
        "vu, règles gelées `images-gel-1` (`docs/reports/corot-test-gele.md`) ; ses pièges "
        "réutilisaient des images du lot, donc plus faciles. Autres rapports : "
        "`docs/reports/*-verification-opus.md`.",
        "- Des **dessins préparatoires** et des fac-similés reproduits dans une notice peuvent "
        "être pris pour l'estampe.",
        "- Le **tri des passages** (`category`) a été réglé sur Meryon et Degas et se transpose "
        "mal : sur Corot beaucoup de passages restent `unclassified`. Sur Meryon, `describes` + "
        "`comments` : 13/16 justes, rappel 13/17 (jugement de modèle, "
        "`docs/reports/i2-mesure-opus.md`).",
        "- Tous les passages de la notice sont gardés, y compris états, ventes, dimensions et "
        "renvois : filtrer sur `category` selon l'usage.",
        "- Texte OCR brut, non corrigé ; des blocs commencent au milieu d'une phrase. Certaines "
        "découpes incluent une légende imprimée.",
        "- Une notice à plusieurs images répète ses passages : séparer entraînement et test par "
        "`artwork.local_id`, pas par paire.",
        *[
            f"- `{v['id']}` : {v['excluded']['text_tdm_not_allow']} paires exclues, droit de "
            "fouille du texte non établi (fiche d'inventaire)."
            for v in volumes
            if v["excluded"]["text_tdm_not_allow"]
        ],
        "",
        "## Ouvrir la source d'un exemple",
        "",
        "1. Prendre une ligne de `pairs.jsonl` et ouvrir `image.path` (découpe).",
        "2. Ouvrir `image.viewer_url` : la page numérisée dans la visionneuse Internet Archive. "
        "`image.bbox` (x0, y0, x1, y1, de 0 à 1, origine en haut à gauche) situe l'image sur "
        "`image.source_url`.",
        "3. Pour un passage, ouvrir la vue `passages[].view` : remplacer le numéro après `/page/n` "
        "dans l'URL de la visionneuse par `view - 1`. `text` est l'extrait exact "
        "`[char_start:char_end]` du texte OCR de cette vue (vérifié à l'export).",
        "4. `evidence` dit par quelle règle l'image a été rattachée à la notice.",
    ]
    return "\n".join(lines) + "\n"
