"""Follow-up questions: rewriting "and pets?" into "Are pets allowed?" using the conversation.

The earlier exchanges are used only to understand what a follow-up refers to. The rewritten
question is then answered exactly like any other, from the lease alone: earlier answers are never
evidence. The rewrite is shown to the user ("Answered as: ..."), so a wrong reading is visible.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

REWRITE_PROMPT_VERSION = "rewrite-v3"
MAX_EXCHANGES = 3
MAX_ANSWER_CHARS = 1500

REWRITE_SYSTEM_PROMPT = """\
You decide whether a renter's latest question about their lease depends on the earlier
conversation, and if it does, make it stand on its own.

Rules:
- Most questions already stand on their own, even short ones and bare topics ("window screens",
  "smoke detectors", "Can I put up shelves?"). Return those exactly as written, even if the
  earlier conversation was about something related.
- Rewrite only a question that cannot be understood alone: one that refers back ("it", "that",
  "they", "there", "what about...", "and if...") or leaves out its subject ("By what day?",
  "How much is it?").
- When you rewrite, replace the missing or referring part with enough of what it refers to that
  the question is clear on its own, and add nothing else: no details, conditions or reasons from
  the earlier conversation. Example: after "Do I need permission to sublet?", "Does it have to be
  signed?" becomes "Does permission to sublet have to be signed?" (not "Does it have to be
  signed by the landlord within 10 days?").
- Do not answer the question. Do not add facts, amounts, dates or clause numbers.
- Return one question, in the renter's voice."""


@dataclass(frozen=True, slots=True)
class Exchange:
    """An earlier question in the conversation and the answer's text."""

    question: str
    answer: str


class ModelRewrite(BaseModel):
    question: str = Field(description="The latest question, rewritten to stand on its own.")


def rewrite_user_prompt(question: str, previous: Sequence[Exchange]) -> str:
    turns = "\n\n".join(
        f"Renter: {e.question}\nLeaseLens: {e.answer[:MAX_ANSWER_CHARS]}"
        for e in previous[-MAX_EXCHANGES:]
    )
    return (
        f"Earlier conversation:\n\n{turns}\n\nLatest question: {question}\n\n"
        "Rewrite the latest question so it stands on its own."
    )


def _normalised(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().rstrip("?.! ").casefold()


def same_question(a: str, b: str) -> bool:
    """True if two questions differ only in case, spacing or final punctuation."""
    return _normalised(a) == _normalised(b)
