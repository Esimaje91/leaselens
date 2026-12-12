"""The answer format the model must produce, and the check that grounds it in the lease.

The model returns statements, each labelled ``lease_says`` (what the lease states) or
``explanation`` (the model's own reasoning or summary), with the IDs of the sentences it relies
on. Validation never trusts the model about the lease's text:

- unknown sentence IDs are dropped (and counted);
- a ``lease_says`` statement left with no valid citation is marked unverified;
- an answer is ``grounded`` only if at least one statement has a valid citation.

What it cannot check: whether a cited sentence actually supports the statement (faithfulness).
That needs evaluation (Phase 5).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from leaselens.qa.sources import Sentence, Source


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    PARTIALLY_ANSWERED = "partially_answered"
    NOT_IN_LEASE = "not_in_lease"


class StatementKind(StrEnum):
    LEASE_SAYS = "lease_says"
    EXPLANATION = "explanation"


# --- What the model must return (sent to Ollama as a JSON schema) ------------------------------


class ModelStatement(BaseModel):
    text: str = Field(description="One sentence of the answer, in plain English.")
    kind: Literal["lease_says", "explanation"] = Field(
        description="lease_says: states what the lease says. explanation: your own summary, "
        "reasoning or suggestion, not stated in the lease."
    )
    sentence_ids: list[str] = Field(
        description='IDs of the lease sentences this statement relies on, e.g. ["2.3"]. '
        "Required for lease_says; optional for explanation."
    )


class ModelAnswer(BaseModel):
    status: Literal["answered", "partially_answered", "not_in_lease"] = Field(
        description="not_in_lease if the sources do not address the question."
    )
    statements: list[ModelStatement]


# --- What we return after validation -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GroundedStatement:
    text: str
    kind: StatementKind
    citations: tuple[Sentence, ...]
    verified: bool  # explanation: always True (no claim about the lease); lease_says: has citations


@dataclass(frozen=True, slots=True)
class GroundedAnswer:
    status: AnswerStatus
    statements: tuple[GroundedStatement, ...]
    grounded: bool
    invalid_citations: int  # sentence IDs the model made up or mistyped


def sentence_index(sources: Sequence[Source]) -> dict[str, Sentence]:
    return {s.id: s for source in sources for s in source.sentences}


def ground_statement(
    statement: ModelStatement, by_id: Mapping[str, Sentence]
) -> tuple[GroundedStatement | None, int]:
    """The statement with its citations looked up (None if it has no text), and how many of
    its sentence IDs did not exist."""
    ids = list(dict.fromkeys(i.strip().strip("[]") for i in statement.sentence_ids))
    citations = tuple(by_id[i] for i in ids if i in by_id)
    kind = StatementKind(statement.kind)
    text = statement.text.strip()
    grounded = GroundedStatement(
        text=text,
        kind=kind,
        citations=citations,
        verified=kind is StatementKind.EXPLANATION or bool(citations),
    )
    return (grounded if text else None), len(ids) - len(citations)


def ground_answer(answer: ModelAnswer, sources: Sequence[Source]) -> GroundedAnswer:
    by_id = sentence_index(sources)
    invalid = 0
    statements = []
    grounded = False
    for model_statement in answer.statements:
        statement, missing = ground_statement(model_statement, by_id)
        invalid += missing
        if statement is not None:
            statements.append(statement)
            grounded = grounded or bool(statement.citations)
    return GroundedAnswer(
        status=AnswerStatus(answer.status),
        statements=tuple(statements),
        grounded=grounded,
        invalid_citations=invalid,
    )
