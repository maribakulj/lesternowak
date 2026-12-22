"""Pilote de vérification (C6) : file d'éléments, serveur local, export gold.

Indépendant de la source : un adaptateur transforme un jeu de données en `ReviewItem`.
Adaptateurs : Terracottas et slices Gallica (`gallica-notices`) ; en ajouter un = une fonction
dans `ADAPTERS`.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lesternowak.annotation import GoldRecord, load_slice
from lesternowak.export import append_event, read_jsonl, write_jsonl
from lesternowak.models import (
    GOLD_FUNCTIONS,
    AnnotationEvent,
    ArtworkRef,
    Link,
    LinkStatus,
    PassageFunction,
    Relation,
    ReviewArtwork,
    ReviewHighlight,
    ReviewItem,
    ReviewPassage,
    ReviewProposal,
    ReviewSource,
    Run,
    Span,
)


def item_id_for(corpus: str, link_id: str | None, span_id: str, artwork_id: str) -> str:
    key = f"{corpus}|{link_id or ''}|{span_id}|{artwork_id}"
    return "rev_" + hashlib.sha256(key.encode()).hexdigest()[:12]


# --- adaptateur Terracottas -------------------------------------------------------------------


def _highlights(text: str, art: ArtworkRef) -> list[ReviewHighlight]:
    """Identifiants et titre de l'œuvre présents dans le passage (indices, pas preuve)."""
    pats = [
        ("inventory", re.escape(art.inventory_number)),
        ("catalogue", r"\bcats?\.\s*\d+(?:\s*[\u2013-]\s*\d+)?"),
        ("title", re.escape(art.title)),
    ]
    out: list[ReviewHighlight] = []
    for label, pat in pats:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            out.append(ReviewHighlight(start=m.start(), end=m.end(), label=label))
    return sorted(out, key=lambda h: (h.start, h.end))


def _rights_summary(link: Link) -> str:
    by: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for r in link.rights:
        by[(r.asset, r.decision.value, r.basis)].append(r.action)
    return " ; ".join(
        f"{asset} {dec} ({', '.join(acts)}) : {basis}"
        for (asset, dec, basis), acts in sorted(by.items())
    )


def terracottas_items(slice_dir: Path) -> list[ReviewItem]:
    sl = load_slice(slice_dir)
    spans = {s.id: s for s in sl.spans}
    arts = {a.id: a for a in sl.artworks}
    assets = {a.id: a for a in sl.assets}
    corpus = "getty-terracottas"
    items = []
    for lk in sl.links:
        sp, art = spans[lk.span_id], arts[lk.artwork_id]
        ev = lk.evidence[0]
        fn = None if lk.role == PassageFunction.unclassified else lk.role
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus, lk.id, sp.id, art.id),
                corpus=corpus,
                link_id=lk.id,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=art.title,
                    catalogue_number=art.catalogue_number,
                    accession_number=art.inventory_number,
                    other_ids={"getty_dor_id": str(art.getty_dor_id)},
                    collection_url=art.collection_url,
                    image_url=None,
                    image_display_allowed=False,  # droits d'image inconnus : lien seulement
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=sp.section_label,
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=_highlights(sp.text, art),
                source=ReviewSource(url=assets[sp.asset_id].url),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=fn,
                    evidence_mechanism=ev.mechanism,
                    explanation=ev.explanation,
                ),
                rights_summary=_rights_summary(lk),
            )
        )
    return items


# --- adaptateur slices Gallica (volume -> slice, `catalogue.py`) ------------------------------

_NUMBER_START = re.compile(r"^\s*\d{1,4}(?:\s*[-\u2013]\s*\d{1,4})?")


def gallica_items(slice_dir: Path) -> list[ReviewItem]:
    """Un élément par lien E1 notice -> œuvre locale : passage, numéro de notice surligné, image
    de la page (précalculée `medres`) et figure liée par numéro de légende si elle existe."""
    from lesternowak.gallica import GallicaClient
    from lesternowak.models import Figure, RightsDecision

    spans = {s.id: s for s in read_jsonl(slice_dir / "spans.jsonl", Span)}
    arts = {a.id: a for a in read_jsonl(slice_dir / "artworks.jsonl", ArtworkRef)}
    links = read_jsonl(slice_dir / "links.jsonl", Link)
    figs = read_jsonl(slice_dir / "figures.jsonl", Figure)
    params = read_jsonl(slice_dir / "runs.jsonl", Run)[0].params
    corpus, ark = params["catalogue"], params["ark"]
    fig_of = {f.linked_artwork_local_id: f for f in figs if f.linked_artwork_local_id}
    items = []
    for lk in links:
        sp, art = spans[lk.span_id], arts[lk.artwork_id]
        ref = sp.page_refs[0]
        fig = fig_of.get(art.artwork_local_id)
        shown = False
        if fig:
            shown = any(
                r.action == "display_pilot" and r.decision.value == "allow"
                for r in fig.image_rights
                if isinstance(r, RightsDecision)
            )
        hl = []
        m = _NUMBER_START.match(sp.text)
        if m and art.local_label and sp.text.startswith(art.local_label):
            hl.append(ReviewHighlight(start=m.start(), end=m.end(), label="notice_number"))
        ev = lk.evidence[0]
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus, lk.id, sp.id, art.id),
                corpus=corpus,
                link_id=lk.id,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=art.local_label or "",
                    catalogue_number=art.catalogue_number or None,
                    other_ids={"artwork_local_id": art.artwork_local_id or ""},
                    image_url=fig.image_url if fig else None,
                    image_display_allowed=shown,
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=corpus,
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=hl,
                source=ReviewSource(
                    url=f"https://gallica.bnf.fr/ark:/12148/{ark}/f{ref.view}",
                    page_label=ref.page_label,
                    page_image_url=GallicaClient.url("medres", ark, n=ref.view),
                ),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=None,
                    evidence_mechanism=ev.mechanism,
                    explanation=ev.explanation,
                ),
                rights_summary=_rights_summary(lk),
            )
        )
    return items


def _ia_highlights(sp: Span, attrs: list[dict], used: set[str]) -> list[ReviewHighlight]:
    """Attributs locaux situés dans le passage (offsets de page -> offsets du passage)."""
    out = []
    for a in attrs:
        if a["asset_id"] != sp.asset_id:
            continue
        s, e = a["char_start"] - sp.char_start, a["char_end"] - sp.char_start
        if 0 <= s < e <= len(sp.text) and sp.text[s:e] == a["text"]:
            tag = " (résolution)" if a["kind"] in used else ""
            out.append(ReviewHighlight(start=s, end=e, label=a["kind"] + tag))
    return sorted(out, key=lambda h: (h.start, h.end))


def ia_notices_items(slice_dir: Path) -> list[ReviewItem]:
    """Slice `ia_djvu` : un élément passage <-> œuvre locale par lien E1 (image Met CC0 si la
    résolution E2 l'autorise, attributs de résolution surlignés) et, par œuvre résolue, un
    élément distinct `identity` (œuvre locale = fiche Met proposée), à vérifier séparément."""
    from lesternowak.models import RightsDecision

    spans = {s.id: s for s in read_jsonl(slice_dir / "spans.jsonl", Span)}
    arts = {a.id: a for a in read_jsonl(slice_dir / "artworks.jsonl", ArtworkRef)}
    links = read_jsonl(slice_dir / "links.jsonl", Link)
    params = read_jsonl(slice_dir / "runs.jsonl", Run)[0].params
    corpus, ident = params["catalogue"], params["identifier"]
    res = {
        r["artwork_id"]: r
        for r in (
            json.loads(x)
            for x in (slice_dir / "resolutions.jsonl").read_text("utf-8").splitlines()
            if x
        )
    }

    def source(sp: Span) -> ReviewSource:
        n = sp.page_refs[0].view - 1
        return ReviewSource(
            url=f"https://archive.org/details/{ident}/page/n{n}/mode/1up",
            page_label=f"vue {n + 1}",
            page_image_url=f"https://archive.org/download/{ident}/page/n{n}_w800.jpg",
        )

    def used_signals(art: ArtworkRef) -> set[str]:
        r = res.get(art.id)
        if not r or not r["signals"]:
            return set()
        sg = r["signals"][0]
        out = set()
        if sg.get("credit_line") is not None or sg.get("accession_year"):
            out.add("credit")
        if sg.get("dimensions"):
            out.add("dimensions")
        if sg.get("artist") is not None:
            out.add("artist")
        return out

    items: list[ReviewItem] = []
    first_span: dict[str, Span] = {}
    for lk in links:
        if lk.status == LinkStatus.unresolved:  # aucune proposition à vérifier
            continue
        sp, art = spans[lk.span_id], arts[lk.artwork_id]
        first_span.setdefault(art.id, sp)
        r = res.get(art.id)
        met = bool(r and r["image_license"] in ("cc0", "public_domain") and r["image_url"])
        ev = lk.evidence[0]
        note = ""
        if r:
            note = (
                f" Image : fiche Met {r['ref_id']} proposée par E2 composite, identité "
                "non vérifiée (voir l'élément identity)."
            )
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus, lk.id, sp.id, art.id),
                corpus=corpus,
                link_id=lk.id,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=art.local_label or "",
                    accession_number=r["accession_number"] if r else None,
                    other_ids={
                        "artwork_local_id": art.artwork_local_id or "",
                        **({"met_ref_id": r["ref_id"]} if r else {}),
                    },
                    collection_url=r["collection_url"] if r else None,
                    image_url=r["image_url"] if met else None,
                    image_display_allowed=met
                    and any(
                        x.action == "display_pilot" and x.decision.value == "allow"
                        for x in lk.rights
                        if isinstance(x, RightsDecision) and x.asset == "images"
                    ),
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=corpus,
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=_ia_highlights(sp, art.local_attributes, used_signals(art)),
                source=source(sp),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=None,
                    evidence_mechanism=ev.mechanism,
                    explanation=ev.explanation + note,
                ),
                rights_summary=_rights_summary(lk),
            )
        )
    for aid, r in res.items():
        art, sp = arts[aid], first_span[aid]
        met = r["image_license"] in ("cc0", "public_domain") and bool(r["image_url"])
        sig = r["signals"][0] if r["signals"] else {}
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus + "|identity", None, sp.id, art.id),
                corpus=corpus,
                kind="identity",
                link_id=None,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=f"{r['title']} — {r['artist']}",
                    accession_number=r["accession_number"],
                    other_ids={
                        "artwork_local_id": art.artwork_local_id or "",
                        "met_ref_id": r["ref_id"],
                        "met_credit_line": r["credit_line"],
                    },
                    collection_url=r["collection_url"],
                    image_url=r["image_url"] if met else None,
                    image_display_allowed=met,
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=corpus + " (identité)",
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=_ia_highlights(sp, art.local_attributes, used_signals(art)),
                source=source(sp),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=None,
                    evidence_mechanism="identity_E2_composite",
                    explanation=(
                        "Identité : l'œuvre de cette notice est-elle la fiche Met affichée ? "
                        f"Signaux concordants : {json.dumps(sig, ensure_ascii=False)} ; candidat "
                        "unique ; proposition par règle, non validée. Décision : about = même "
                        "objet, not_about = autre objet, unsure = indécidable."
                    ),
                ),
                rights_summary="image : Met Open Access (CC0) ; texte : domaine public (fiche C1)",
            )
        )
    return items


def ia_numbered_items(slice_dir: Path) -> list[ReviewItem]:
    """Slice `ia_djvu_numbered` (catalogue d'estampes) : un élément par lien E1 proposé (les liens
    `unresolved`, notices à numérotation trouée ou suspecte, ne sont pas présentés). Chaque élément
    porte le numéro de catalogue (« Delteil 31 »), les objets AIC candidats avec leur lien, et
    l'image de l'objet AIC seulement si la résolution E0 est unique ET que les droits d'image du
    lien l'autorisent. Par estampe à objet AIC unique, un élément `identity` distinct."""
    from lesternowak.models import LinkStatus, RightsDecision

    spans = {s.id: s for s in read_jsonl(slice_dir / "spans.jsonl", Span)}
    arts = {a.id: a for a in read_jsonl(slice_dir / "artworks.jsonl", ArtworkRef)}
    links = read_jsonl(slice_dir / "links.jsonl", Link)
    params = read_jsonl(slice_dir / "runs.jsonl", Run)[0].params
    corpus, ident, catalogue = params["catalogue"], params["identifier"], params["print_catalogue"]
    res = {
        r["artwork_id"]: r
        for r in (
            json.loads(x)
            for x in (slice_dir / "resolutions.jsonl").read_text("utf-8").splitlines()
            if x
        )
    }

    def source(sp: Span) -> ReviewSource:
        n = sp.page_refs[0].view - 1
        return ReviewSource(
            url=f"https://archive.org/details/{ident}/page/n{n}/mode/1up",
            page_label=f"vue {n + 1}",
            page_image_url=f"https://archive.org/download/{ident}/page/n{n}_w800.jpg",
        )

    def other_ids(art: ArtworkRef) -> dict[str, str]:
        r = res[art.id]
        out = {"artwork_local_id": art.artwork_local_id or "", "resolution": r["status"]}
        if r["status"] == "resolved":
            out["aic_ref_id"] = r["ref_id"]
        elif r["status"] == "ambiguous":
            out["aic_candidates"] = " ; ".join(
                f"{e['ref_id']} {','.join(x for x in e['states'] if x) or 'état ?'} "
                f"{e['collection_url']}"
                for e in art.external_ids
            )
        return out

    def shown(art: ArtworkRef, lk: Link | None) -> bool:
        r = res[art.id]
        ok = r["status"] == "resolved" and bool(r["image_url"]) and r["is_public_domain"]
        if lk is None:
            return ok
        return ok and any(
            x.action == "display_pilot" and x.decision.value == "allow"
            for x in lk.rights
            if isinstance(x, RightsDecision) and x.asset == "images"
        )

    def note(art: ArtworkRef) -> str:
        r = res[art.id]
        if r["status"] == "resolved":
            return (
                f" Estampe : {catalogue} {art.catalogue_number} = objet AIC {r['ref_id']} "
                "(E0, objet unique, identité non vérifiée : voir l'élément identity)."
            )
        if r["status"] == "ambiguous":
            return (
                f" {catalogue} {art.catalogue_number} cité par {len(r['candidates'])} objets AIC "
                "(épreuves ou états) : aucun choisi, aucune image."
            )
        return f" {catalogue} {art.catalogue_number} : aucun objet AIC correspondant."

    items: list[ReviewItem] = []
    first_span: dict[str, Span] = {}
    for lk in links:
        if lk.status == LinkStatus.unresolved:
            continue
        sp, art = spans[lk.span_id], arts[lk.artwork_id]
        first_span.setdefault(art.id, sp)
        r, ev = res[art.id], lk.evidence[0]
        ok = shown(art, lk)
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus, lk.id, sp.id, art.id),
                corpus=corpus,
                link_id=lk.id,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=art.local_label or "",
                    catalogue_number=f"{catalogue} {art.catalogue_number}",
                    other_ids=other_ids(art),
                    collection_url=r["collection_url"] if r["status"] == "resolved" else None,
                    image_url=r["image_url"] if ok else None,
                    image_display_allowed=ok,
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=sp.section_label.split(" · ")[-1],
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=_ia_highlights(sp, art.local_attributes, set()),
                source=source(sp),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=None,
                    evidence_mechanism=ev.mechanism,
                    explanation=ev.explanation + note(art),
                ),
                rights_summary=_rights_summary(lk),
            )
        )
    for aid, r in res.items():
        if r["status"] != "resolved" or aid not in first_span:
            continue
        art, sp = arts[aid], first_span[aid]
        ok = shown(art, None)
        items.append(
            ReviewItem(
                item_id=item_id_for(corpus + "|identity", None, sp.id, art.id),
                corpus=corpus,
                kind="identity",
                link_id=None,
                artwork=ReviewArtwork(
                    id=art.id,
                    title=f"{art.local_label} = {r['title']} ({r['artist']})",
                    catalogue_number=f"{catalogue} {art.catalogue_number}",
                    other_ids=other_ids(art),
                    collection_url=r["collection_url"],
                    image_url=r["image_url"] if ok else None,
                    image_display_allowed=ok,
                ),
                passage=ReviewPassage(
                    span_id=sp.id,
                    text=sp.text,
                    section=corpus + " (identité)",
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                ),
                highlights=[],
                source=source(sp),
                proposal=ReviewProposal(
                    relation=Relation.about,
                    function=None,
                    evidence_mechanism="identity_E0_print_catalogue",
                    explanation=(
                        f"Identité : la notice « {art.local_label} » désigne-t-elle l'objet AIC "
                        f"affiché ? Clé E0 : ({catalogue}, {params['artist_token']}, "
                        f"{art.catalogue_number}), objet AIC unique ; proposition par règle, non "
                        "validée. Décision : about = même estampe, not_about = autre estampe, "
                        "unsure = indécidable."
                    ),
                ),
                rights_summary="image : AIC, domaine public (CC0 selon artic.edu/terms) ; "
                "texte : domaine public (fiche d'inventaire)",
            )
        )
    return items


def quire_figures_items(slice_dir: Path) -> list[ReviewItem]:
    from lesternowak.quire_review import quire_items

    return quire_items(slice_dir)


ADAPTERS: dict[str, Callable[[Path], list[ReviewItem]]] = {
    "getty-terracottas": terracottas_items,
    "gallica-notices": gallica_items,
    "ia-notices": ia_notices_items,
    "ia-numbered": ia_numbered_items,
    "quire-figures": quire_figures_items,
}


# --- file priorisée ----------------------------------------------------------------------------


def _round_robin(groups: list[list]) -> list:
    out, i = [], 0
    while any(groups):
        for g in groups:
            if i < len(g):
                out.append(g[i])
        i += 1
        groups = [g for g in groups if i < len(g)] or [[]]
    return out


def diversity_order(items: list[ReviewItem], seed: int) -> list[ReviewItem]:
    """Alterne section, type de preuve, puis œuvre ; ordre interne tiré de façon déterministe."""

    def h(it: ReviewItem) -> str:
        return hashlib.sha256(f"{seed}|{it.item_id}".encode()).hexdigest()

    def mech(it: ReviewItem) -> str:
        return it.proposal.evidence_mechanism if it.proposal else ""

    buckets: dict[tuple, dict[str, list[ReviewItem]]] = defaultdict(lambda: defaultdict(list))
    for it in sorted(items, key=h):
        buckets[(it.passage.section, mech(it))][it.artwork.id].append(it)
    groups = [
        _round_robin([v for _, v in sorted(by_art.items())])
        for _, by_art in sorted(buckets.items())
    ]
    return _round_robin(groups)


_PROPOSAL_IDS = ("resolution", "aic_ref_id", "aic_candidates")


def blind_view(it: ReviewItem) -> ReviewItem:
    """Élément présenté à l'aveugle : ni la proposition, ni ses indices. Pour une identité, le
    titre se limite à l'étiquette locale (avant « = »), sans fiche ni image de l'objet proposé ;
    pour tout élément, le statut de résolution, l'identifiant et les candidats externes (AIC) sont
    retirés, ainsi que le lien et l'image de la fiche qui les révéleraient."""
    art = it.artwork
    upd: dict = {}
    extra: dict = {}
    if it.kind == "identity":
        upd.update(
            title=art.title.split(" = ", 1)[0],
            collection_url=None,
            image_url=None,
            image_display_allowed=False,
        )
    if any(k in art.other_ids for k in _PROPOSAL_IDS):
        upd["other_ids"] = {k: v for k, v in art.other_ids.items() if k not in _PROPOSAL_IDS}
        upd.update(collection_url=None, image_url=None, image_display_allowed=False)
        # les droits d'image dépendent de la résolution : leur détail la révélerait
        extra["rights_summary"] = (
            "détail des droits masqué à l'aveugle (il dépend de la proposition) ; "
            "voir la fiche d'inventaire du volume"
        )
    new_art = art.model_copy(update=upd) if upd else art
    return it.model_copy(update={"blind": True, "proposal": None, "artwork": new_art, **extra})


def build_queue(items: list[ReviewItem], blind_rate: float, seed: int) -> list[ReviewItem]:
    if not 0 <= blind_rate <= 1:
        raise ValueError("blind_rate hors de [0, 1]")
    n_blind = round(blind_rate * len(items))
    drawn = sorted(
        items, key=lambda it: hashlib.sha256(f"blind|{seed}|{it.item_id}".encode()).hexdigest()
    )
    blind_ids = {it.item_id for it in drawn[:n_blind]}
    out = []
    for it in diversity_order(items, seed):
        if it.item_id in blind_ids:
            it = blind_view(it)
        out.append(it)
    return out


def check_texts(items: list[ReviewItem], spans: dict[str, Span]) -> None:
    for it in items:
        sp = spans[it.passage.span_id]
        assert it.passage.text == sp.text, f"texte différent du span {sp.id}"
        for h in it.highlights:
            assert 0 <= h.start < h.end <= len(sp.text), f"surlignage hors passage {sp.id}"


def make_queue(adapter: str, slice_dir: Path, blind_rate: float, seed: int) -> list[ReviewItem]:
    items = ADAPTERS[adapter](slice_dir)
    if adapter == "getty-terracottas":
        check_texts(items, {s.id: s for s in load_slice(slice_dir).spans})
    return build_queue(items, blind_rate, seed)


def make_combined_queue(
    specs: list[tuple[str, Path]], blind_rate: float, seed: int
) -> list[ReviewItem]:
    """File unique sur plusieurs slices ((adaptateur, dossier)) ; diversité entre corpus."""
    items: list[ReviewItem] = []
    for adapter, d in specs:
        part = ADAPTERS[adapter](d)
        if adapter == "getty-terracottas":
            check_texts(part, {s.id: s for s in load_slice(d).spans})
        items += part
    ids = [i.item_id for i in items]
    if len(set(ids)) != len(ids):
        raise ValueError("item_id en double dans la file combinée")
    return build_queue(items, blind_rate, seed)


def write_queue(path: Path, items: list[ReviewItem]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(path, items)


def read_queue(path: Path) -> list[ReviewItem]:
    return read_jsonl(path, ReviewItem)


# --- événements --------------------------------------------------------------------------------


def last_events(events: list[AnnotationEvent]) -> dict[str, AnnotationEvent]:
    """Dernière décision par élément (une re-décision s'ajoute, rien n'est réécrit)."""
    out: dict[str, AnnotationEvent] = {}
    for ev in sorted(events, key=lambda e: e.timestamp):
        if ev.item_id:
            out[ev.item_id] = ev
    return out


class ReviewError(ValueError):
    pass


STATUS_OF_RELATION = {
    Relation.about: LinkStatus.validated,
    Relation.group: LinkStatus.validated,
    Relation.context: LinkStatus.rejected,
    Relation.mentions: LinkStatus.rejected,
    Relation.not_about: LinkStatus.rejected,
    Relation.unsure: LinkStatus.unresolved,
}
STATUS_NAME = {v.value: v for v in STATUS_OF_RELATION.values()}
NEEDS_FUNCTION = {Relation.about, Relation.group}


def make_event(item: ReviewItem, body: dict, annotator: str, now: datetime) -> AnnotationEvent:
    """Le statut est dérivé de la relation ; une `decision` fournie doit lui être cohérente."""
    try:
        relation = Relation(body.get("relation"))
        function = PassageFunction(body["function"]) if body.get("function") else None
    except ValueError as e:
        raise ReviewError(f"valeur invalide : {e}") from e
    if function == PassageFunction.unclassified:
        raise ReviewError("fonction invalide")
    status = STATUS_OF_RELATION[relation]
    given = body.get("decision")
    if given is not None and STATUS_NAME.get(given) != status:
        raise ReviewError(f"décision {given!r} incohérente avec la relation {relation.value}")
    if relation in NEEDS_FUNCTION and function is None:
        raise ReviewError("relation about/group : fonction obligatoire")
    elapsed = body.get("elapsed_ms")
    if elapsed is not None and (not isinstance(elapsed, int) or elapsed < 0):
        raise ReviewError("elapsed_ms invalide")
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > 5000:
        raise ReviewError("note invalide")
    check = body.get("record_check")
    if check not in (None, "ok", "artist_wrong", "label_wrong", "unsure"):
        raise ReviewError(f"record_check invalide : {check!r}")
    return AnnotationEvent(
        link_id=item.link_id,
        before=LinkStatus.machine_proposed,
        after=status,
        annotator=annotator,
        note=note,
        timestamp=now,
        item_id=item.item_id,
        span_id=item.passage.span_id,
        artwork_id=item.artwork.id,
        relation=relation,
        function=function,
        blind=item.blind,
        elapsed_ms=elapsed,
        record_check=check,
    )


def import_decisions(
    items: list[ReviewItem], docs: list[dict], annotator: str, known: list[AnnotationEvent]
) -> list[AnnotationEvent]:
    """Décisions saisies sur une page de vérification distante -> événements append-only.
    Tout ou rien : une décision invalide ou étrangère au lot refuse l'import. Les décisions déjà
    importées (même élément, même heure) sont ignorées."""
    by_id = {i.item_id: i for i in items}
    seen = {(e.item_id, e.timestamp) for e in known}
    out = []
    for d in sorted(docs, key=lambda d: str(d.get("decided_at", ""))):
        item = by_id.get(d.get("item_id"))
        if item is None:
            raise ReviewError(f"élément hors du lot : {d.get('item_id')!r}")
        try:
            at = datetime.fromisoformat(d["decided_at"])
        except (KeyError, TypeError, ValueError) as e:
            raise ReviewError(f"date de décision invalide ({item.item_id})") from e
        if at.tzinfo is None:
            raise ReviewError(f"date sans fuseau horaire ({item.item_id})")
        ev = make_event(item, d, annotator, at)
        if (ev.item_id, ev.timestamp) not in seen:
            seen.add((ev.item_id, ev.timestamp))
            out.append(ev)
    return out


def stats(items: list[ReviewItem], events: list[AnnotationEvent]) -> dict:
    last = last_events(events)
    done = [e for k, e in last.items() if k in {i.item_id for i in items}]
    times = [e.elapsed_ms for e in done if e.elapsed_ms is not None]
    return {
        "total": len(items),
        "decided": len(done),
        "mean_ms": round(sum(times) / len(times)) if times else None,
    }


# --- export gold -------------------------------------------------------------------------------


def export_gold(queue: Path, events_path: Path, out: Path) -> int:
    items = {i.item_id: i for i in read_queue(queue)}
    events = read_jsonl(events_path, AnnotationEvent)
    sha = hashlib.sha256(events_path.read_bytes()).hexdigest() if events_path.exists() else ""
    records = []
    for iid, ev in last_events(events).items():
        it = items.get(iid)
        if it is None or it.kind == "identity":  # l'identité n'est pas un lien passage-œuvre
            continue
        if ev.relation is not None:
            rel = ev.relation
        elif ev.after == LinkStatus.unresolved:
            rel = Relation.unsure
        elif ev.after == LinkStatus.rejected:
            rel = Relation.not_about
        else:
            rel = it.proposal.relation if it.proposal else Relation.unsure
        if ev.after == LinkStatus.unresolved:
            rel = Relation.unsure
        fn = ev.function or (it.proposal.function if it.proposal else None)
        if fn is not None and fn not in GOLD_FUNCTIONS:
            fn = None
        records.append(
            GoldRecord(
                span_id=it.passage.span_id,
                artwork_id=it.artwork.id,
                relation=rel,
                function=fn.value if fn else "",
                annotator=ev.annotator,
                annotated_at=ev.timestamp.isoformat(),
                note=ev.note,
                sheet_sha256=sha,
            )
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(out, records)
    return len(records)


# --- serveur -----------------------------------------------------------------------------------

CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src https: http:; connect-src 'self'; base-uri 'none'; form-action 'none'"
)
MAX_BODY = 64 * 1024


def _public_event(ev: AnnotationEvent, item: ReviewItem) -> dict:
    d = ev.model_dump(mode="json")
    if item.blind:
        d["link_id"] = None
    return d


def make_server(
    queue: Path, events: Path, annotator: str, host: str = "127.0.0.1", port: int = 8765
) -> ThreadingHTTPServer:
    from lesternowak.review_ui import PAGE

    items = read_queue(queue)
    by_id = {i.item_id: i for i in items}
    lock = threading.Lock()
    allowed_hosts = {"127.0.0.1", "localhost", "[::1]", host}

    def state() -> dict:
        evs = read_jsonl(events, AnnotationEvent)
        last = last_events(evs)
        shown = []
        for it in items:
            d = it.model_dump(mode="json")
            a = d["artwork"]
            if not a["image_display_allowed"]:
                a["image_url"] = None  # affichage interdit : jamais transmis à la page
            if it.blind:
                d["link_id"] = None  # correspondance item_id -> link_id côté serveur seulement
            shown.append(d)
        return {
            "annotator": annotator,
            "items": shown,
            "events": {k: _public_event(v, by_id[k]) for k, v in last.items() if k in by_id},
            "stats": stats(items, evs),
        }

    class Handler(BaseHTTPRequestHandler):
        server_version = "lesternowak-review"

        def log_message(self, *a):  # silence
            pass

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "").rsplit(":", 1)[0] in allowed_hosts

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json; charset=utf-8")

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "hôte refusé"})
            if self.path == "/":
                return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            if self.path == "/api/state":
                with lock:
                    return self._json(200, state())
            self._json(404, {"error": "inconnu"})

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "hôte refusé"})
            if self.path != "/api/decision":
                return self._json(404, {"error": "inconnu"})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._json(415, {"error": "JSON attendu"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n <= 0 or n > MAX_BODY:
                    raise ValueError
                body = json.loads(self.rfile.read(n))
                if not isinstance(body, dict):
                    raise ValueError
                it = by_id[body["item_id"]]
                ev = make_event(it, body, annotator, datetime.now(UTC))
            except (ValueError, KeyError, TypeError, ReviewError) as e:
                return self._json(400, {"error": str(e) or "requête invalide"})
            with lock:
                append_event(events, ev)
                return self._json(
                    200, {"ok": True, "stats": stats(items, read_jsonl(events, AnnotationEvent))}
                )

    return ThreadingHTTPServer((host, port), Handler)
