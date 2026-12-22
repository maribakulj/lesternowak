"""Lot I1 : paires image de l'œuvre + passages de sa notice, pour un volume `ia_djvu_numbered`.

Lit les liens de la tranche déjà construite par `ia-build` (les passages ne sont pas modifiés ;
ils sont triés par les règles de la config, voir `passage_triage`),
découpe les reproductions dans les pages numérisées et les rattache aux notices par la
mise en page. Aucun texte n'est produit ici. Les pages manquantes au cache sont demandées à Internet
Archive par le client habituel (1 requête par seconde, arrêt au premier 403/429).
"""

from __future__ import annotations

import io
import json
from collections import Counter
from datetime import UTC, date, datetime, time
from pathlib import Path

from PIL import Image, ImageDraw

from lesternowak import export
from lesternowak import ia_numbered as nb
from lesternowak import passage_triage as triage
from lesternowak.ia_djvu import IA_BASE, IAClient, _sha, _sheet, parse_djvu
from lesternowak.models import (
    Decision,
    Evidence,
    ImagePair,
    Link,
    LinkStatus,
    PageFigure,
    RightsDecision,
    Run,
    Span,
)
from lesternowak.page_images import Box, NoticeAnchor, attribute, detect_regions

CROP_MAX = 1000
CROP_PAD = 0.004


def book_image_rights(sheet: dict, at: datetime) -> list[RightsDecision]:
    """Droits des reproductions du livre : la fiche d'inventaire seule peut donner `allow`."""
    block = sheet.get("book_images") or {}
    ok = block.get("pd_status") is True and bool(block.get("pd_basis"))
    if isinstance(block.get("checked_at"), date):
        at = datetime.combine(block["checked_at"], time(), UTC)
    return [
        RightsDecision(
            asset="images",
            action=a,
            decision=Decision.allow if ok else Decision.unknown,
            basis=block["pd_basis"] if ok else "droits des reproductions du volume non établis",
            evidence_url=block.get("evidence_url", ""),
            checked_at=at,
        )
        for a in nb.IMAGE_ACTIONS
    ]


def page_image(client: IAClient, identifier: str, view: int) -> tuple[Image.Image, str]:
    """Image d'une vue (vue v = page IA n<v-1>), depuis le cache sinon par le réseau."""
    url = f"{IA_BASE}/download/{identifier}/page/n{view - 1}_w700.jpg"
    name = f"pages/f{view}.jpg"
    path = client.cache_root / identifier / name
    body = path.read_bytes() if path.exists() else client.fetch(identifier, name, url).body
    return Image.open(io.BytesIO(body)).convert("RGB"), url


def crop(page: Image.Image, bbox: Box) -> Image.Image:
    x0, y0, x1, y1 = bbox
    out = page.crop(
        (
            int(max(0.0, x0 - CROP_PAD) * page.width),
            int(max(0.0, y0 - CROP_PAD) * page.height),
            int(min(1.0, x1 + CROP_PAD) * page.width),
            int(min(1.0, y1 + CROP_PAD) * page.height),
        )
    )
    out.thumbnail((CROP_MAX, CROP_MAX))
    return out


def contact_sheet(out: Path, pairs: list[ImagePair], labels: dict[str, str]) -> Path:
    """Toutes les découpes avec vue, notice et statut (rouge : `unresolved`)."""
    cols, cw, ch = 10, 220, 240
    rows = (len(pairs) + cols - 1) // cols or 1
    sheet = Image.new("RGB", (cols * cw, rows * ch), "white")
    draw = ImageDraw.Draw(sheet)
    for i, p in enumerate(pairs):
        x, y = i % cols * cw, i // cols * ch
        im = Image.open(out / p.figure.local_path)
        im.thumbnail((cw - 10, ch - 34))
        sheet.paste(im, (x + 5, y + 30))
        unresolved = p.status == LinkStatus.unresolved
        color = "red" if unresolved else "black"
        draw.text(
            (x + 5, y + 2),
            f"v{p.figure.view}  n. {labels.get(p.artwork_id or '', '?')}  "
            f"{len(p.span_ids)} passages",
            fill=color,
        )
        if unresolved:
            draw.text((x + 5, y + 15), "unresolved", fill=color)
            draw.rectangle([x + 1, y + 1, x + cw - 2, y + ch - 2], outline="red", width=2)
    path = out / "pairs_contact_sheet.png"
    sheet.save(path)
    return path


def mark_abnormal(
    cfg: nb.NumberedConfig, pairs: list[ImagePair], spans_of: dict[str, list[str]]
) -> None:
    """Paires d'une notice anormalement chargée (images ou passages) : `unresolved`."""
    images = Counter(p.artwork_id for p in pairs if p.artwork_id)
    max_images = nb.abnormal_limit(list(images.values()), cfg.image_floor, cfg.image_factor)
    max_spans = nb.abnormal_limit(
        [len(v) for v in spans_of.values()], cfg.passage_floor, cfg.passage_factor
    )
    for p in pairs:
        if not p.artwork_id:
            continue
        why = []
        if images[p.artwork_id] > max_images:
            why.append(f"{images[p.artwork_id]} images (limite {max_images:g})")
        if len(spans_of.get(p.artwork_id, [])) > max_spans:
            why.append(f"{len(spans_of[p.artwork_id])} passages (limite {max_spans:g})")
        if why:
            p.status = LinkStatus.unresolved
            p.evidence.explanation += (
                " Notice anormalement chargée par rapport à la médiane du volume : "
                + ", ".join(why)
                + " ; pages de lettrage ou de table probablement absorbées."
            )


def build_pairs(
    cfg: nb.NumberedConfig, client: IAClient, out: Path, root: Path = Path(".")
) -> dict:
    from lesternowak.getty_quire import git_version

    t0 = datetime.now(UTC)
    links = export.read_jsonl(out / "links.jsonl", Link)
    if not links:
        raise FileNotFoundError(f"{out / 'links.jsonl'} absent ou vide : lancer d'abord ia-build")
    rules = triage.load_rules(cfg.raw.get("passage_triage"))
    spans = {sp.id: sp for sp in export.read_jsonl(out / "spans.jsonl", Span)}
    djvu = client.djvu(cfg.identifier)
    pages = parse_djvu(djvu.body)
    entries, _ = nb.segment_numbered(pages, cfg)
    rights = book_image_rights(_sheet(cfg, root), t0)  # type: ignore[arg-type]
    run = Run(
        id="run_pairs_" + t0.strftime("%Y%m%dT%H%M%S"),
        code_version=git_version(),
        params={
            "catalogue": cfg.id,
            "djvu_sha256": djvu.sha256,
            "rule": "I1 page_layout",
            "triage": "I2 passage_triage",
        },
        started_at=t0,
    )

    by_key, anchors = {}, []
    for e in entries:
        key, _ = nb.local_artwork_id(cfg, e)
        by_key[key] = e
        head = pages[e.page].blocks[e.block].lines[0].bbox
        anchors.append(
            NoticeAnchor(
                key,
                e.page + 1,
                head[1],
                max([pi for pi, _, _ in e.body], default=e.page) + 1,
                head[0],
                head[2],
            )
        )
    spans_of: dict[str, list[str]] = {}
    for lk in links:
        spans_of.setdefault(lk.artwork_id, []).append(lk.span_id)
    unknown = set(spans_of) - set(by_key)
    if unknown:
        raise ValueError(f"{out} ne correspond pas à ce volume : relancer ia-build")

    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    for old in images.glob("pair_*.jpg"):
        old.unlink()
    pairs: list[ImagePair] = []
    without_image: list[int] = []
    rejected: dict[str, int] = {}
    last = min(cfg.last_page, len(pages))
    for view in range(cfg.first_page, last + 1):
        page, url = page_image(client, cfg.identifier, view)
        lines = [(ln.text, ln.bbox) for b in pages[view - 1].blocks for ln in b.lines]
        regions = detect_regions(page, lines)
        for r in regions:
            if r.rejected:
                rejected[r.rejected] = rejected.get(r.rejected, 0) + 1
        kept = [r for r in regions if not r.rejected]
        if not kept:
            without_image.append(view)
        for r in kept:
            att = attribute(view, r.bbox, anchors)
            key, why = att.key, att.reason
            status = LinkStatus.machine_proposed if key else LinkStatus.unresolved
            if key:
                e = by_key[key]
                # dernière notice trouvée, mais le volume en annonce d'autres : trou après elle
                open_end = e is entries[-1] and e.number_end < cfg.last_number
                if att.rule == "continuation" and open_end and not e.suspect:
                    status, key = LinkStatus.unresolved, None
                    why = (
                        f"le volume annonce des numéros jusqu'à {cfg.last_number} et aucun n'est "
                        f"lu après le {e.label} : l'image peut appartenir à une notice non lue"
                    )
                elif e.followed_by_gap or e.suspect:
                    status = LinkStatus.unresolved
                    why = "numérotation trouée ou suspecte : un en-tête a pu ne pas être lu"
                    if att.rule == "continuation":
                        key = None  # l'image peut appartenir à la notice dont l'en-tête manque
                if e.column_ambiguous:
                    status = LinkStatus.unresolved
                    why = "page à deux colonnes : partage du texte entre notices voisines incertain"
                if key and not spans_of.get(key):
                    status, why = LinkStatus.unresolved, "notice sans passage lié"
            quoted = ""
            if key:
                e = by_key[key]
                quoted = f"{e.label}. — {e.title}"
            expl = {
                "header_above": "en-tête de la notice au-dessus de l'image sur la même page",
                "continuation": "page sans en-tête : notice qui se poursuit depuis une page "
                "précédente",
                "unresolved": att.reason,
            }[att.rule]
            if why and why != expl:
                expl += " ; " + why
            if r.doubt:
                status = LinkStatus.unresolved
                expl += " ; " + r.doubt
            pid = "pair_" + _sha(f"{cfg.identifier}|{view}|{[round(v, 3) for v in r.bbox]}")[:12]
            rel = f"images/{pid}.jpg"
            crop(page, r.bbox).save(out / rel, quality=90)
            pairs.append(
                ImagePair(
                    id=pid,
                    artwork_id=key,
                    candidate_artwork_ids=list(att.candidates),
                    figure=PageFigure(
                        view=view,
                        bbox=r.bbox,
                        score=r.score,
                        source_image_url=url,
                        viewer_url=f"{IA_BASE}/details/{cfg.identifier}/page/n{view - 1}/mode/1up",
                        local_path=rel,
                    ),
                    span_ids=spans_of.get(key, []) if key else [],
                    evidence=Evidence(
                        mechanism=f"page_layout:{att.rule}",
                        quoted_heading=quoted,
                        explanation=expl + " ; non vérifié.",
                    ),
                    status=status,
                    rights=rights,
                    run_id=run.id,
                )
            )

    mark_abnormal(cfg, pairs, spans_of)
    triaged = {i: triage.classify(spans[i], rules) for p in pairs for i in p.span_ids}
    for p in pairs:
        p.passages = [triaged[i] for i in p.span_ids]
    export.write_jsonl(out / "pairs.jsonl", pairs)
    export.write_jsonl(out / "pairs_runs.jsonl", [run])
    labels = {k: e.label for k, e in by_key.items()}
    sheet_path = contact_sheet(out, pairs, labels)
    proposed = {p.artwork_id for p in pairs if p.status == LinkStatus.machine_proposed}
    with_image = {p.artwork_id for p in pairs if p.artwork_id}
    report = {
        "catalogue": cfg.id,
        "pages": last - cfg.first_page + 1,
        "notices": len(entries),
        "notices_with_image": len(with_image),
        "notices_with_proposed_pair": len(proposed),
        "notices_without_image": [e.label for k, e in by_key.items() if k not in with_image],
        "images": len(pairs),
        "pairs_proposed": sum(p.status == LinkStatus.machine_proposed for p in pairs),
        "pairs_unresolved": sum(p.status == LinkStatus.unresolved for p in pairs),
        "pages_without_image": without_image,
        "regions_rejected": rejected,
        "passage_categories": dict(Counter(t.category for t in triaged.values())),
        "contact_sheet": str(sheet_path),
        "client_requests": client.requests,
    }
    (out / "pairs_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), "utf-8"
    )
    return report
