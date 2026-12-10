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
