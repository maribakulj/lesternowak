"""Un passage dit-il quelque chose de l'œuvre, ou n'est-ce qu'un titre, une cote, un crédit ?

Règle formelle, prudente : on retire les segments reconnus comme titre, dimensions, signature,
provenance ou référence, puis on compte les mots de prose restants. Le passage reste intact :
il reçoit seulement un drapeau (`no_analysis`), et reste lié à son œuvre.
"""

import re

MIN_PROSE_WORDS = 9

_SEGMENT = re.compile(r"(?<=[.;:!?])\s+(?=[A-ZÉÈÀ«(\d])|\n(?=[A-ZÉÈÀ])")
# anglais (Met 1926) : cotes de salle intercalées par l'OCR, et lignes « Ex coll.: … »
_NOISE_ENG = re.compile(
    r"(?m)^\W*(?:[A-Z]\w{0,3}\d*\s?-\s?\d{1,2}|\d{3,4}-\d{1,2}|Gallery|Wing\s+\S{1,3}|\d{1,2})(?=\s)"
    r"|Ex\s+coll[\s\S]*?(?=\n\n|\nH[.\d]|\Z)"
)
_WORD = re.compile(r"[a-zà-ÿœæ]{2,}")
_METADATA = {
    "fre": re.compile(
        r"""^\W*(?:
        (?:[TBC]\.\s*)?(?:H|II|Il|IL|IT)\s*[.,;:]\s*\W*[\dIloOa,.]      # dimensions
        |[TBC]\.\s*(?:H|I)|L\w?\.\s*\d|Fig\b|Buste\b|T[êe]te\s+gr|Forme\b
        |Sign[ée]\b|Dat[ée]\b|Don\b|Legs\b|L[ée]gu[ée]\b|Envoi\b|Acquis|Achet[ée]|Donn[ée]\b
        |Salons?\b|Exposition\b|Grav[ée]\b|Landon\b|Filhol\b|Estimation\b
        |Collection\b|Ancienne\s+collection\b|Mus[ée]e\s+(?:Nap|Roy)|Ce\s+tableau\s+est\s+actuellement
        |[ÉE]tude\s+d[^,;:]{0,25}\W*$|R[ée]serves\b
        )""",
        re.VERBOSE,
    ),
    "eng": re.compile(
        r"""^\W*(?:
        H\s*[.,:]\s*\W*[\dIlo]|W\s*[.,:]\s*\W*\d|Canvas\b|Wood\b|Panel\b|Signed\b|Dated\b|Inscribed\b
        |Ex\s+coll|Bulletin\b|Gifts?\b|Bequest\b|Purchase\b|Lent\b|Anonymous\s+gift|Presented\b
        |Wing\b|Gallery\b|ill\b|pp?\.|Catalogue\b
        )""",
        re.VERBOSE,
    ),
}


# renvois : seuls la parenthèse ou le renvoi sont retirés, jamais la suite du segment
_XREF = {
    "fre": re.compile(
        r"\((?:Voir|Planche)\b[^()]{0,60}\)|(?<![^\s])(?:Voir|Planche)\b[^.;()]{0,40}(?:[.;]|$)",
        re.MULTILINE,
    ),
    "eng": re.compile(r"\(See\b[^()]{0,60}\)|(?<![^\s])See\b[^.;()]{0,40}(?:[.;]|$)", re.MULTILINE),
}


def prose_words(text: str, language: str, heading: str | None = None) -> int:
    """Nombre de mots de prose hors titre et métadonnées. `heading` : titre exact, s'il est en
    tête du passage."""
    body = text
    if heading and body.startswith(heading):
        body = body[len(heading) :]
    if language == "eng":
        body = _NOISE_ENG.sub("", body)
    if language in _XREF:
        body = _XREF[language].sub("", body)
    meta = _METADATA.get(language)
    n = 0
    for seg in _SEGMENT.split(body):
        if meta and meta.match(seg):
            continue
        n += len(_WORD.findall(seg))
    return n


def content_flag(text: str, language: str, heading: str | None = None) -> str | None:
    return "no_analysis" if prose_words(text, language, heading) < MIN_PROSE_WORDS else None
