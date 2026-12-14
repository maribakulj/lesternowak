"""J2 : lexique d'alias, détection de mentions et rattachement B1/B2 (règles seules).

Une mention est un extrait exact du passage (`text[char_start:char_end] == surface`). Les règles
ne produisent que des statuts `machine_proposed` ou `unresolved` : jamais `validated`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from lesternowak.models import Evidence, Link, LinkStatus, Relation, Span

MentionKind = Literal["explicit", "specific", "weak", "group"]
KIND_RANK = {"explicit": 0, "specific": 1, "weak": 2, "group": 3}
RANGE_RE = re.compile(r"(?<!\w)cats?\.\s*(\d+)\s*[\u2013-]\s*(\d+)(?!\w)", re.IGNORECASE)

MECHANISMS = {
    "explicit": ("explicit_mention", "E0"),
    "specific": ("alias_mention", "E2"),
    "weak": ("weak_alias_mention", "E2"),
    "group": ("group_mention", "E2"),
}


class Mention(BaseModel):
    char_start: int  # relatif au texte du passage
    char_end: int
    surface: str  # exactement text[char_start:char_end]
    alias: str
    kind: MentionKind
    artwork_ids: list[str]


class Alias(BaseModel):
    text: str
    kind: MentionKind
    artwork_ids: list[str]
    source: str = ""


class Lexicon(BaseModel):
    version: int
    aliases: list[Alias]
    catalogue_numbers: dict[int, str]  # numéro de catalogue -> id d'œuvre


def load_lexicon(path: Path) -> Lexicon:
    data = yaml.safe_load(Path(path).read_text("utf-8"))
    aliases: list[Alias] = []
    numbers: dict[int, str] = {}
    for w in data.get("works", []):
        numbers[int(w["catalogue_number"])] = w["id"]
        for a in w["aliases"]:
            if a["kind"] not in ("explicit", "specific", "weak"):
                raise ValueError(f"kind inconnu : {a['kind']}")
            aliases.append(
                Alias(text=a["text"], kind=a["kind"], artwork_ids=[w["id"]], source=a["source"])
            )
    for g in data.get("group_aliases", []):
        aliases.append(
            Alias(text=g["text"], kind="group", artwork_ids=list(g["artworks"]), source=g["source"])
        )
    return Lexicon(version=data["version"], aliases=aliases, catalogue_numbers=numbers)


def _alias_re(text: str) -> re.Pattern[str]:
    """Insensible à la casse, sauf une lettre capitale finale isolée (« Siren A » ≠ « siren a »)."""
    words = text.split()
    head = r"\s+".join(re.escape(w) for w in words)
    if len(words) > 1 and len(words[-1]) == 1 and words[-1].isupper():
        head = r"\s+".join(re.escape(w) for w in words[:-1])
        return re.compile(rf"(?<!\w)(?i:{head})\s+{re.escape(words[-1])}(?!\w)")
    return re.compile(rf"(?<!\w){head}(?!\w)", re.IGNORECASE)


def find_mentions(text: str, lexicon: Lexicon) -> list[Mention]:
    """Mentions sans chevauchement (la plus longue gagne, puis la plus à gauche), triées."""
    cands: list[Mention] = []
    for al in lexicon.aliases:
        for m in _alias_re(al.text).finditer(text):
            cands.append(
                Mention(
                    char_start=m.start(),
                    char_end=m.end(),
                    surface=m.group(),
                    alias=al.text,
                    kind=al.kind,
                    artwork_ids=al.artwork_ids,
                )
            )
    for m in RANGE_RE.finditer(text):
        lo, hi = int(m.group(1)), int(m.group(2))
        ids = [i for n, i in sorted(lexicon.catalogue_numbers.items()) if lo <= n <= hi]
        cands.append(
            Mention(
                char_start=m.start(),
                char_end=m.end(),
                surface=m.group(),
                alias=f"cats. {lo}\u2013{hi}",
                kind="group",
                artwork_ids=ids,
            )
        )
    cands.sort(key=lambda c: (-(c.char_end - c.char_start), c.char_start, KIND_RANK[c.kind]))
    taken: list[Mention] = []
    for c in cands:
        if not c.artwork_ids:
            continue
        if any(c.char_start < t.char_end and t.char_start < c.char_end for t in taken):
            continue
        taken.append(c)
    taken.sort(key=lambda c: c.char_start)
    for c in taken:
        assert text[c.char_start : c.char_end] == c.surface, "offsets de mention invalides"
    return taken


def _is_group_discussion(span: Span) -> bool:
    return span.section_label.endswith("Discussion")


def _evidence_for(m: Mention, art_id: str, relation: str) -> Evidence:
    mech, level = MECHANISMS[m.kind]
    return Evidence(
        mechanism=mech,
        quoted_heading=m.surface,
        explanation=(
            f"{level} : mention « {m.surface} » (alias « {m.alias} », type {m.kind}) aux "
            f"caractères {m.char_start}-{m.char_end} du passage, visant {art_id} ; "
            f"relation proposée : {relation}."
        ),
    )


def _decide(
    mentions: list[Mention], candidates: list[str], mode: str
) -> dict[str, tuple[str, list[Evidence]]]:
    """candidat -> (relation 'about'|'group'|'unresolved', preuves) sans la continuité."""
    out: dict[str, tuple[str, list[Evidence]]] = {}
    for art in candidates:
        mine = [m for m in mentions if art in m.artwork_ids]
        strong = [m for m in mine if m.kind in ("explicit", "specific")]
        relation, used = "unresolved", []
        if strong:
            relation, used = "about", strong
        elif mode == "b2":
            weak = [m for m in mine if m.kind == "weak"]
            others = [
                m
                for m in mentions
                if m.kind != "weak" and any(o != art and o in candidates for o in m.artwork_ids)
            ]
            if weak and not others:
                relation, used = "about", weak
            elif [m for m in mine if m.kind == "group"]:
                relation, used = "group", [m for m in mine if m.kind == "group"]
        if relation == "about" and mode == "b2":
            used = used + [m for m in mine if m.kind == "weak" and m not in used]
        seen, ev = set(), []
        for m in used:
            key = (m.kind, m.surface.lower())
            if key not in seen:
                seen.add(key)
                ev.append(_evidence_for(m, art, relation))
        out[art] = (relation, ev)
    return out


def _abstention(span: Span, mentions: list[Mention], mode: str) -> Evidence:
    if mentions:
        listed = "; ".join(
            f"« {m.surface} » ({m.kind}, {m.char_start}-{m.char_end})" for m in mentions
        )
        why = f"aucune mention ne vise ce candidat selon les règles {mode.upper()} : {listed}"
    else:
        why = "aucune mention du lexique dans le passage"
    return Evidence(
        mechanism="mention_abstention",
        quoted_heading=span.section_label,
        explanation=f"Abstention ({mode.upper()}) : {why}.",
    )


def link_by_mentions(
    spans: list[Span], base_links: list[Link], lexicon: Lexicon, mode: str
) -> list[Link]:
    """Rattachement B1/B2 des paragraphes de discussion de groupe ; le reste est inchangé."""
    if mode not in ("b1", "b2"):
        raise ValueError(f"mode inconnu : {mode}")
    span_by_id = {s.id: s for s in spans}
    by_span: dict[str, list[Link]] = defaultdict(list)
    for lk in base_links:
        sp = span_by_id.get(lk.span_id)
        if sp is not None and _is_group_discussion(sp):
            by_span[lk.span_id].append(lk)
    groups: dict[tuple[str, str | None], dict[int, Span]] = defaultdict(dict)
    for sid in by_span:
        sp = span_by_id[sid]
        groups[(sp.section_label, sp.group_title)][sp.paragraph_index] = sp

    decisions: dict[str, dict[str, tuple[str, list[Evidence]]]] = {}
    mentions_of: dict[str, list[Mention]] = {}
    for sid, links in by_span.items():
        mentions_of[sid] = find_mentions(span_by_id[sid].text, lexicon)
        decisions[sid] = _decide(mentions_of[sid], [lk.artwork_id for lk in links], mode)

    if mode == "b2":
        direct = {
            sid: dict(dec) for sid, dec in decisions.items()
        }  # avant continuité : sans chaînage
        for sid in by_span:
            dec = decisions[sid]
            if any(rel != "unresolved" for rel, _ in dec.values()):
                continue
            sp = span_by_id[sid]
            prev = groups[(sp.section_label, sp.group_title)].get(sp.paragraph_index - 1)
            if prev is None:
                continue
            prev_about = [a for a, (rel, _) in direct[prev.id].items() if rel == "about"]
            if len(prev_about) == 1 and prev_about[0] in dec:
                art = prev_about[0]
                dec[art] = (
                    "about",
                    [
                        Evidence(
                            mechanism="discourse_continuity",
                            quoted_heading=sp.section_label,
                            explanation=(
                                f"E3 : aucun référent au paragraphe {sp.paragraph_index + 1} ; "
                                f"le paragraphe précédent de la section « {sp.section_label} » "
                                f"porte exactement sur {art} (relation about) ; continuité, "
                                "preuve plus faible."
                            ),
                        )
                    ],
                )

    out: list[Link] = []
    for lk in base_links:
        if lk.span_id not in by_span:
            out.append(lk)
            continue
        rel, ev = decisions[lk.span_id][lk.artwork_id]
        run_id = f"run_j2_{mode}_v{lexicon.version}"
        if rel == "unresolved":
            out.append(
                lk.model_copy(
                    update={
                        "status": LinkStatus.unresolved,
                        "relation": None,
                        "evidence": [
                            _abstention(span_by_id[lk.span_id], mentions_of[lk.span_id], mode)
                        ],
                        "run_id": run_id,
                    }
                )
            )
        else:
            out.append(
                lk.model_copy(
                    update={
                        "status": LinkStatus.machine_proposed,
                        "relation": Relation(rel),
                        "evidence": ev,
                        "run_id": run_id,
                    }
                )
            )
    return out
