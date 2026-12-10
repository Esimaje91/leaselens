"""Analysis formats: what the model must return, and the validated result we store and serve.

The result models are stored as JSON in ``lease_analyses.result`` and returned by the API
unchanged. ``ANALYSIS_PROMPT_VERSION`` (stored alongside) identifies the format and prompts.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

# --- What the model must return ----------------------------------------------------------------


class ModelField(BaseModel):
    status: Literal["stated", "blank_in_form", "not_in_lease", "unclear"] = Field(
        description="stated: the lease gives this term. blank_in_form: the lease has blanks "
        "(like ____) where this term should be filled in. not_in_lease: the excerpts do not "
        "cover it. unclear: covered, but ambiguous or contradictory."
    )
    summary: str = Field(
        description="One or two plain-English sentences. Copy figures exactly as written in the "
        "lease; never invent amounts or dates."
    )
    sentence_ids: list[str] = Field(description='IDs of the sentences relied on, e.g. ["2.3"].')


class FlagCategory(StrEnum):
    ONE_SIDED = "one_sided"
    UNUSUAL = "unusual"
    AMBIGUOUS = "ambiguous"
    BLANK_OR_INCOMPLETE = "blank_or_incomplete"
    DEADLINE_OR_PENALTY = "deadline_or_penalty"


class ModelFlag(BaseModel):
    category: Literal[
        "one_sided", "unusual", "ambiguous", "blank_or_incomplete", "deadline_or_penalty"
    ]
    sentence_ids: list[str] = Field(description="IDs of the sentences the flag is about.")
    reason: str = Field(description="One sentence: why a renter should look at this closely.")
    question_to_ask: str = Field(description="One question the renter could ask the landlord.")


class ModelFlags(BaseModel):
    flags: list[ModelFlag] = Field(
        description="Clauses worth a closer look. Most clauses are routine; an empty list is fine."
    )


# --- The validated result ----------------------------------------------------------------------


class FieldStatus(StrEnum):
    STATED = "stated"
    BLANK_IN_FORM = "blank_in_form"
    NOT_IN_LEASE = "not_in_lease"
    UNCLEAR = "unclear"


class CitedSentence(BaseModel):
    sentence_id: str
    text: str = Field(description="The lease's own text, looked up by our code.")
    chunk_index: int
    section_number: str | None
    section_title: str | None
    page_start: int
    start_offset: int
    page_end: int
    end_offset: int


class KeyTerm(BaseModel):
    key: str
    label: str
    status: FieldStatus
    summary: str
    citations: list[CitedSentence]
    notices: list[str] = Field(
        description="Problems found by validation, e.g. an unsupported figure."
    )


class ReviewFlag(BaseModel):
    category: FlagCategory
    reason: str
    question_to_ask: str
    citations: list[CitedSentence]


class AnalysisUsage(BaseModel):
    llm_calls: int
    prompt_tokens: int
    output_tokens: int
    seconds: float


class AnalysisResult(BaseModel):
    key_terms: list[KeyTerm]
    flags: list[ReviewFlag]
    notices: list[str]
    usage: AnalysisUsage
