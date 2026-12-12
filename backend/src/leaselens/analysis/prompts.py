"""Prompts for lease analysis. Bump ``ANALYSIS_PROMPT_VERSION`` whenever a prompt or the result
format changes: stored analyses record it, so results stay attributable."""

from collections.abc import Sequence

from leaselens.analysis.fields import FieldSpec
from leaselens.qa.sources import Source, render_sources

ANALYSIS_PROMPT_VERSION = "analysis-v3.1"

_SHARED_RULES = """\
- Use only the numbered lease sentences provided; never general knowledge of what leases say.
- Cite the IDs of the sentences you rely on, e.g. ["2.3"]. Use only IDs that appear.
- Copy amounts, dates and numbers exactly as the lease writes them. Never invent or estimate one.
- Do not say whether anything is legal, illegal, enforceable or void: that depends on local law,
  which is not provided.
- A long clause may be split into parts (sources with the same section number, "part 1 of 2"...).
  A part can end mid-sentence and continue in the next part: that is not a defect of the lease."""

_STATUS_RULES = """Status:
- stated: the lease gives this term.
- blank_in_form: the lease has blanks (like ____) where THIS term should be written. Say which \
parts are blank; do not fill them in.
- not_in_lease: the lease does not mention this term. Use this, not blank_in_form, when the term \
is simply absent, even if other parts of the form are blank.
- unclear: covered, but ambiguous or contradictory."""

FIELD_SYSTEM_PROMPT = f"""\
You extract one term from a residential lease, for the renter.

{_STATUS_RULES}

Rules:
{_SHARED_RULES}
- The summary is one or two plain-English sentences."""

WHOLE_LEASE_SYSTEM_PROMPT = f"""\
You extract the key terms of a residential lease, for the renter. You are given the whole lease
and fill in every term listed, each independently.

{_STATUS_RULES}

Rules:
{_SHARED_RULES}
- Each summary is one or two plain-English sentences."""

FLAGS_SYSTEM_PROMPT = f"""\
You point out to a renter two kinds of things in lease clauses, and nothing else:

- deadline_or_penalty: a deadline the TENANT must meet, or a fee, charge or penalty the tenant can
  be made to pay. Not duties of the landlord.
- blank_or_incomplete: a blank (like ____) that is still empty and that the tenant should get
  filled in before signing. Not a blank that already has a value written next to it.

Rules:
{_SHARED_RULES}
- Each flag is about ONE sentence. quote: copy the exact words of that sentence that show the
  deadline, fee or blank, character for character (including the ____ of a blank). Do not
  paraphrase, shorten words or join text from different sentences.
- topic: 2 to 6 plain words naming what it is about, e.g. "Late rent fee", "Move-out notice",
  "Name of the tenant". Not a judgement.
- Do not describe a clause as unfair, unusual, harsh or one-sided.
- Most clauses need no flag. At most 2 per request, the most useful; [] is fine.
- question_to_ask: one neutral question the renter could ask the landlord about it."""


def field_user_prompt(spec: FieldSpec, sources: Sequence[Source]) -> str:
    return (
        f"Term: {spec.label}\nWhat to capture: {spec.guidance}\n\n"
        f"Lease excerpts:\n\n{render_sources(sources)}"
    )


def whole_lease_user_prompt(fields: Sequence[FieldSpec], sources: Sequence[Source]) -> str:
    terms = "\n".join(f"- {f.key}: {f.label}. {f.guidance}" for f in fields)
    return f"Terms to extract:\n{terms}\n\nThe whole lease:\n\n{render_sources(sources)}"


def flags_user_prompt(sources: Sequence[Source]) -> str:
    return (
        f"Lease clauses:\n\n{render_sources(sources)}\n\n"
        "Which deadlines, fees or empty blanks should the renter know about?"
    )
