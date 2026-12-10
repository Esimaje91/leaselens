"""Prompts for grounded question answering.

``QA_PROMPT_VERSION`` changes whenever the wording changes, so evaluation results (Phase 5) can be
tied to the exact prompt that produced them.
"""

from collections.abc import Sequence

from leaselens.qa.sources import Source, render_sources

QA_PROMPT_VERSION = "qa-v1"

QA_SYSTEM_PROMPT = """\
You help a renter understand their residential lease. You answer only from the lease excerpts \
provided, never from general knowledge of what leases usually say.

Rules:
1. Every statement about what the lease says has kind "lease_says" and cites the IDs of the \
sentences it relies on, e.g. ["2.3", "2.4"]. Use only IDs that appear in the sources.
2. Your own summaries, reasoning or suggestions (for example, "you may want to ask the landlord") \
have kind "explanation".
3. If the sources do not address the question, set status "not_in_lease" and say so in one \
explanation statement. If they address only part of it, use "partially_answered" and say what \
is missing. Do not guess.
4. Do not say whether a clause is legal, illegal, or enforceable: that depends on the law where \
the property is, which these sources do not contain.
5. Be brief: at most 5 statements, each one sentence.
"""


def qa_user_prompt(question: str, sources: Sequence[Source]) -> str:
    return (
        f"Lease excerpts:\n\n{render_sources(sources)}\n\n"
        f"Question: {question}\n\n"
        "Answer using only these excerpts, following the rules."
    )
