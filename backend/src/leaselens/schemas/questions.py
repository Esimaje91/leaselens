"""API schemas for asking questions about a document."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from leaselens.qa.grounding import AnswerStatus, StatementKind
from leaselens.services.search_service import Retriever

DISCLAIMER = (
    "LeaseLens explains what your lease says. It is not legal advice; whether a term is "
    "allowed depends on the law where you live. For advice, contact a lawyer or a tenant-rights "
    "organization."
)


class QuestionRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class CitationResponse(BaseModel):
    sentence_id: str = Field(description='As shown to the model, e.g. "2.3".')
    text: str = Field(description="The lease's own text, looked up by our code.")
    chunk_index: int
    section_number: str | None
    section_title: str | None
    page_start: int
    start_offset: int = Field(description="Character offset in page_start's text.")
    page_end: int
    end_offset: int = Field(description="Character offset (exclusive) in page_end's text.")


class StatementResponse(BaseModel):
    text: str
    kind: StatementKind = Field(
        description="lease_says: a claim about the lease's content. explanation: the model's "
        "own summary or suggestion."
    )
    verified: bool = Field(
        description="For lease_says: whether it has at least one valid citation. Unverified "
        "statements must not be presented as what the lease says."
    )
    citations: list[CitationResponse]


class UsageResponse(BaseModel):
    prompt_tokens: int
    output_tokens: int
    duration_ms: int


class QuestionResponse(BaseModel):
    document_id: uuid.UUID
    status: AnswerStatus
    grounded: bool = Field(description="True if at least one statement cites the lease.")
    statements: list[StatementResponse]
    notices: list[str] = Field(description="Anything the reader should know about this answer.")
    model: str | None = Field(description="null if no lease text matched, so no model was asked.")
    prompt_version: str
    context: Literal["whole_lease", "retrieval"] = Field(
        description="whole_lease: the model read the entire lease. retrieval: only the most "
        "relevant excerpts (used for long leases)."
    )
    retrievers: list[Retriever] = Field(description="Search methods used; empty for whole_lease.")
    usage: UsageResponse | None
    disclaimer: str = DISCLAIMER
