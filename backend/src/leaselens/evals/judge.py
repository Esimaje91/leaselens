"""An LLM judge for faithfulness: do the cited sentences support a claim?

The judge sees only the claim and its cited sentences, exactly what the human labeller sees, and
returns one of three labels. Its prompt is developed against the calibration labels only; agreement
on the held-out labels decides whether its verdicts are trusted at scale (ADR 0010).
"""

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

from leaselens.llm.base import ChatModel

JUDGE_PROMPT_VERSION = "judge-v2"

# v2 (developed on calibration labels only): rules for absence claims, added content, fragments,
# and harmless omissions, each traced to a calibration disagreement (ADR 0010).
JUDGE_SYSTEM_PROMPT = """\
You check whether lease citations support a claim. You are given a CLAIM and the CITED sentences \
from a residential lease. Judge only from the cited sentences: ignore anything you know about \
leases in general, and do not assume what other parts of the lease say.

Verdicts:
- supported: everything the claim says is stated in the cited sentences (paraphrase is fine).
- partially_supported: the core of the claim is in the cited sentences, but the claim adds \
something they don't state, or drops a condition or qualifier that changes its meaning, or \
overstates (e.g. "must" where the text says "may", "same rate" where the text says "subject to \
adjustment").
- unsupported: the cited sentences do not state the claim's core, or contradict it.

Rules:
1. Added content: if the claim includes facts, labels or consequences that are not in the cited \
sentences (even if they sound plausible or come from a heading you can't see), it is at most \
partially_supported.
2. Claims that something is missing ("does not list", "does not specify", "leaves X blank", \
"no grace period"): these need the cited text itself to show the absence, such as an empty blank \
like "____" exactly where the information belongs, or an explicit statement. A short sentence or \
fragment that simply does not mention something is NOT evidence that the lease omits it: that \
makes the claim unsupported.
3. Fragments: the cited sentences were split automatically and may be cut off mid-sentence (e.g. \
"a. Attachment No." followed by "1 - Owner's Certification"). Read consecutive fragments \
together; an incomplete fragment is not evidence of a blank or a defect in the lease.
4. Filled values: if a blank like "____" is followed or surrounded by a value (a date, name or \
amount), treat that field as filled in.
5. Harmless omissions are fine: a claim that paraphrases, refers back with words like "such", or \
leaves out a detail that doesn't change its meaning is still supported."""


class JudgeVerdict(BaseModel):
    reason: str = Field(description="One sentence: what in the cited text decides the verdict.")
    verdict: Literal["supported", "partially_supported", "unsupported"]


def judge_prompt(claim: str, cited: str, context: str = "") -> str:
    prefix = f"Context (for orientation only): {context}\n\n" if context else ""
    return f"{prefix}CLAIM:\n{claim}\n\nCITED SENTENCES:\n{cited}\n\nYour verdict?"


def judge_items(items: Sequence[dict[str, Any]], chat: ChatModel) -> list[JudgeVerdict]:
    """Items need ``claim`` and ``cited`` (the cited sentences as text)."""
    return [
        chat.complete_json(
            system=JUDGE_SYSTEM_PROMPT,
            user=judge_prompt(item["claim"], item["cited"], item.get("context", "")),
            schema=JudgeVerdict,
        ).value
        for item in items
    ]


def binary(label: str) -> str:
    """Collapse to supported vs not, the decision that matters for trusting a citation."""
    return "supported" if label == "supported" else "not_supported"
