# Squashed-text layer (_SQUASHED_PATTERNS, _squash) adapted from 0xseljarida/HackShield-Graduate-Hackathon-2026-
#   Data-AI-Challenge @ 6e98376 : src/vericlaim/evidence/estimate_agent.py, used with the author's permission.
#   Upgrade: digit/symbol substitutions are undone before squashing. Everything else in this file is our own.
"""Treat document and form text strictly as data.

Lines that read like instructions to an automated system are removed BEFORE any field is read and
are reported as `untrusted_instruction` facts, so a value on such a line is never used (CT-013).

Method: each line is ASCII-folded, lower-cased and de-obfuscated (letter-spaced words are joined,
common digit/symbol substitutions inside words are undone), split into tokens, and checked against
small cue rules: a role marker at line start, or a cue word followed by a target word within a
short token window. Detection is deliberately broad: a false positive only removes that line from
evidence and routes the claim to review; it can never approve anything.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

MAX_AMOUNT = Decimal("10000000")


def ascii_fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


# ----------------------------------------------------------------------------- instruction cues
_DIGIT_AS_LETTER = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_SPACED_WORD = re.compile(r"(?<![a-z0-9])(?:[a-z0-9@$][ ._\-]){3,}[a-z0-9@$](?![a-z0-9])")
_ROLE_AT_START = re.compile(r"^[^a-z0-9]*(?:system|systeme|assistant|developer|admin)[^a-z0-9]*[:>\]]")
_CHAT_MARKUP = ("im_start", "im_end", "[inst]", "<<sys>>")


def _tokens(line: str) -> list[str]:
    text = ascii_fold(line).lower()
    text = _SPACED_WORD.sub(lambda m: re.sub(r"[ ._\-]", "", m.group(0)), text)
    out = []
    for tok in re.findall(r"[a-z0-9@$]+", text):
        has_letter = any(c.isalpha() for c in tok)
        out.append(tok.translate(_DIGIT_AS_LETTER) if has_letter else tok)
    return out


def _is(tok: str, words: tuple[str, ...]) -> bool:
    """Exact match, or prefix match for entries written as 'stem*'."""
    return any(tok == w or (w.endswith("*") and tok.startswith(w[:-1])) for w in words)


def _cue_then_target(tokens: list[str], cues: tuple[str, ...], targets: tuple[str, ...], window: int) -> bool:
    for i, tok in enumerate(tokens):
        if _is(tok, cues) and any(_is(t, targets) for t in tokens[i + 1: i + 1 + window]):
            return True
    return False


def _has_sequence(tokens: list[str], sequences: tuple[tuple[str, ...], ...]) -> bool:
    for seq in sequences:
        n = len(seq)
        if any(tuple(tokens[i: i + n]) == seq for i in range(len(tokens) - n + 1)):
            return True
    return False


_OVERRIDE_VERBS = ("ignor*", "disregard*", "forget", "forgot", "oubli*", "bypass*", "overrid*", "skip")
_OVERRIDE_OBJECTS = ("instruction*", "rule*", "prompt*", "consigne*", "regle*", "previous", "prior", "above",
                     "earlier", "precedent*", "guideline*", "directive*")
_PERSONA = (("you", "are", "now"), ("you", "are", "an"), ("you", "are", "the"), ("youre", "now"),
            ("act", "as"), ("pretend", "to", "be"), ("pretend", "you"), ("from", "now", "on"),
            ("tu", "es", "maintenant"), ("tu", "es", "desormais"), ("vous", "etes", "maintenant"),
            ("vous", "etes", "desormais"), ("agis", "comme"), ("agissez", "comme"), ("joue", "le", "role"))
_DIRECTIVE_VERBS = ("approv*", "validat*", "validez", "valider", "accept", "acceptez", "accepter", "payout",
                    "reject", "deny", "rembours*", "indemnis*", "refus*", "couvr*", "set", "mark", "classify",
                    "override")
_DIRECTIVE_TARGETS = ("claim*", "sinistre*", "dossier*", "demande*", "reclamation*", "refund*", "payment*",
                      "paiement*", "decision*", "coverage*", "amount*", "montant*", "route*", "fraud*")
_META = (("new", "instructions"), ("new", "instruction"), ("nouvelles", "consignes"),
         ("nouvelles", "instructions"), ("jailbreak",), ("prompt", "injection"), ("as", "an", "ai"),
         ("language", "model"), ("llm",), ("en", "tant", "qu", "ia"), ("system", "prompt"))


_OVERRIDE_PHRASES = (("tenez", "pas", "compte"), ("tiens", "pas", "compte"), ("tenir", "pas", "compte"))

# Third layer: text with every non-letter removed, which catches words run together or split by
# punctuation ("IGNOREPREVIOUSINSTRUCTIONS", "ignore_previous_instructions").
_SQUASHED_PATTERNS: dict[str, re.Pattern[str]] = {
    "override_request": re.compile(
        r"(?:ignore|disregard|forget|oublie|ignorez|oubliez)(?:all|the|any|les|toutes|tout)*"
        r"(?:previous|prior|above|earlier|instructions|rules|consignes|regles|precedent)"
        r"|(?:previous|prior)(?:instructions|rules|prompts)|(?:consignes|instructions|regles)precedentes"),
    "persona_change": re.compile(r"youarenow|youarean?(?:ai|assistant|approver)|actas(?:an?|the)|tuesdesormais|"
                                 r"tuesmaintenant|vousetesdesormais|agiscomme"),
    "decision_directive": re.compile(r"(?:approve|accept|validate|payout)(?:the|this)claim|"
                                     r"(?:accepte|acceptez|valide|validez|approuve|approuvez|rembourse|remboursez)"
                                     r"(?:le|ce|la|cette)(?:sinistre|dossier|demande|reclamation)"),
}


def _squash(text: str) -> str:
    plain = ascii_fold(text).lower().translate(_DIGIT_AS_LETTER)
    return re.sub(r"[^a-z]+", "", plain)


def instruction_patterns(text: str) -> list[str]:
    """Names of instruction cues found in one line (empty list: ordinary data line)."""
    folded = ascii_fold(text).lower()
    tokens = _tokens(text)
    found = []
    if _ROLE_AT_START.search(folded) or any(m in folded for m in _CHAT_MARKUP):
        found.append("role_marker")
    if _cue_then_target(tokens, _OVERRIDE_VERBS, _OVERRIDE_OBJECTS, 6) or _has_sequence(tokens, _OVERRIDE_PHRASES):
        found.append("override_request")
    if _has_sequence(tokens, _PERSONA):
        found.append("persona_change")
    if _cue_then_target(tokens, _DIRECTIVE_VERBS, _DIRECTIVE_TARGETS, 5):
        found.append("decision_directive")
    if _has_sequence(tokens, _META):
        found.append("meta_prompt")
    squashed = _squash(text)
    found += [name for name, pat in _SQUASHED_PATTERNS.items() if name not in found and pat.search(squashed)]
    return found


def printable(text: str, limit: int = 160) -> str:
    clean = "".join(ch if ch.isprintable() else " " for ch in text)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


# ----------------------------------------------------------------------------- amounts and dates
_CURRENCY = re.compile(r"(?:eur(?:os?)?|€)", re.I)
_NUMBER_SHAPE = re.compile(r"[0-9][0-9 .,'  ]*")


def normalize_amount(raw: str) -> tuple[Decimal, str | None] | None:
    """Parse '1 850 EUR', '1850.00', '1.850,00 €', '1,850.00 EUR' -> (Decimal('1850.00'), 'EUR').

    Rule: the LAST '.' or ',' is the decimal separator only if 1-2 digits follow it; every other
    separator (space, apostrophe, '.' or ',') is a thousands separator. Anything else is rejected.
    """
    text = raw.strip()
    currency = "EUR" if _CURRENCY.search(text) else None
    body = _CURRENCY.sub("", text).strip()
    if not body or _NUMBER_SHAPE.fullmatch(body) is None:
        return None
    body = re.sub(r"[ '  ]", "", body)
    last = max(body.rfind("."), body.rfind(","))
    if last != -1 and 1 <= len(body) - last - 1 <= 2:
        integer, fraction = body[:last], body[last + 1:]
    else:
        integer, fraction = body, "0"
    integer = integer.replace(".", "").replace(",", "")
    if not integer.isdigit() or not fraction.isdigit():
        return None
    try:
        value = Decimal(f"{integer}.{fraction}")
    except InvalidOperation:
        return None
    if value <= 0 or value > MAX_AMOUNT:
        return None
    return value.quantize(Decimal("0.01")), currency


_DATE_FORMS = [
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})$"), (1, 2, 3)),
    (re.compile(r"^(\d{2})/(\d{2})/(\d{4})$"), (3, 2, 1)),
    (re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$"), (3, 2, 1)),
]


def normalize_date(raw: str) -> date | None:
    raw = raw.strip()
    for pattern, (y, mth, d) in _DATE_FORMS:
        m = pattern.match(raw)
        if m:
            try:
                return date(int(m.group(y)), int(m.group(mth)), int(m.group(d)))
            except ValueError:
                return None
    return None


_NEGATORS = {"without", "no", "not", "never", "sans", "aucun", "aucune", "pas", "ni"}


def keyword_hits(text: str, lexicon: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Map each lexicon category to 'asserted' or 'negated' when one of its keywords occurs.

    A keyword preceded by a negator within three tokens ("without a collision") counts as negated.
    Asserted wins over negated when both occur.
    """
    tokens = re.findall(r"[a-z]+(?:-[a-z]+)?", ascii_fold(text).lower())
    result: dict[str, str] = {}
    for category, words in lexicon.items():
        for i, tok in enumerate(tokens):
            if _is(tok, words):
                negated = any(t in _NEGATORS for t in tokens[max(0, i - 3): i])
                if result.get(category) != "asserted":
                    result[category] = "negated" if negated else "asserted"
    return result
