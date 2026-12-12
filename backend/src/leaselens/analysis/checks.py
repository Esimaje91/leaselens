"""Deterministic checks on model-written text. These enforce rules the prompt asks for, so a model
that ignores the prompt still can't put an invented figure or a legal conclusion in front of a user.
"""

import re
from collections.abc import Iterable

# Legal conclusions the app has no basis for: no jurisdiction or legal source is consulted, and
# the project rules forbid labelling a clause illegal because it is unusual.
_LEGAL_CONCLUSION = re.compile(
    r"\b(illegal(ly)?|unlawful(ly)?|unenforceable|not enforceable|legally invalid|"
    r"(null and )?void|against the law|"
    r"violat\w*\s+(the\s+|any\s+|state\s+|federal\s+)?(law|statute)s?)\b",
    re.IGNORECASE,
)

# Numbers as written in leases: $1,500.00 / 30 / 5th / 06/30/2013.
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def legal_conclusion(text: str) -> str | None:
    """The first legal-conclusion phrase in ``text``, if any."""
    match = _LEGAL_CONCLUSION.search(text)
    return match.group(0) if match else None


def _numbers(text: str) -> set[str]:
    normalised = set()
    for raw in _NUMBER.findall(text):
        value = raw.replace(",", "").rstrip(".")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        normalised.add(value)
    return normalised


def unsupported_figures(summary: str, cited_texts: Iterable[str]) -> list[str]:
    """Numbers in ``summary`` that appear in none of the cited lease texts, e.g. a rent amount the
    model invented for a blank form. "$200.00" in the lease supports "$200" in a summary."""
    supported: set[str] = set()
    for text in cited_texts:
        supported |= _numbers(text)
    return sorted(_numbers(summary) - supported, key=lambda n: (len(n), n))


# --- Review flags ------------------------------------------------------------------------------

_BLANK_RUN = r"_+(?:\s*_+)*"
_SINGLE, _DOUBLE, _DASH = "['\u2018\u2019]", '["\u201c\u201d]', "[-\u2010\u2013\u2014]"
_QUOTE_CHARS = {
    **dict.fromkeys("'\u2018\u2019", _SINGLE),
    **dict.fromkeys('"\u201c\u201d', _DOUBLE),
    **dict.fromkeys("-\u2013\u2014", _DASH),
}
_WRAPPING_QUOTES = "\"'\u201c\u201d\u2018\u2019"
_QUOTE_TOKEN = re.compile(r"_+(?:\s*_+)*|\s+|.", re.DOTALL)

# Words that show a deadline, a time limit or money the tenant can be charged. A deadline or
# penalty flag whose quote contains none of them is not quoting the deadline or penalty.
_DEADLINE_OR_PENALTY = re.compile(
    r"\d|\$|\b(days?|hours?|weeks?|months?|years?|first|last|due|before|after|within|by|until|"
    r"no later|deadline|notice|late|fees?|charges?|charged|penalt\w*|fines?|forfeit\w*|interest|"
    r"pay\w*|costs?|expenses?|liable|liability|damages|deduct\w*|terminat\w*|evict\w*)\b",
    re.IGNORECASE,
)


def find_quote(quote: str, text: str) -> str | None:
    """The part of ``text`` that ``quote`` copies, as the lease writes it; None if it isn't there.

    Copying is checked strictly except for what a faithful copy can't be blamed for: case,
    spacing, curly versus straight quotes and dashes, the length of a ____ blank, and a final
    full stop."""
    quote = quote.strip().strip(_WRAPPING_QUOTES).strip().rstrip(".,;:").strip()
    if not re.search(r"[A-Za-z]", quote):
        return None  # a bare blank or number says nothing on its own
    parts = []
    for token in _QUOTE_TOKEN.findall(quote):
        if token.startswith("_"):
            parts.append(_BLANK_RUN)
        elif token.isspace():
            parts.append(r"\s+")
        else:
            parts.append(_QUOTE_CHARS.get(token, re.escape(token)))
    match = re.search("".join(parts), text, re.IGNORECASE)
    return match.group(0) if match else None


def has_blank(text: str) -> bool:
    """True if ``text`` contains an unfilled form blank (three or more underscores)."""
    return "___" in text


def names_deadline_or_penalty(text: str) -> bool:
    return _DEADLINE_OR_PENALTY.search(text) is not None


# The landlord undertaking to do something for the tenant ("LANDLORD agrees to give 30 days written
# notice"): a duty of the landlord, not a deadline or charge for the tenant. Deliberately narrow:
# "the Landlord may charge a late fee" is the tenant's cost and is not matched.
_LANDLORD_DUTY = re.compile(
    r"\blandlord\s+(?:hereby\s+)?(?:agrees|covenants|shall|must|will|is required)\s+(?:to\s+)?"
    r"(?:give|provide|notify|send|refund|return|repair|maintain|deliver|furnish|comply)\b",
    re.IGNORECASE,
)


def landlord_duty(quote: str) -> bool:
    """True if ``quote`` states something the landlord must do for the tenant."""
    return _LANDLORD_DUTY.search(quote) is not None
