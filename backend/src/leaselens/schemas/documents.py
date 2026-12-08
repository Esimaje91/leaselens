"""API schemas for document endpoints."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from leaselens.ingestion.models import WarningCode


class PageResponse(BaseModel):
    page_number: int = Field(ge=1, description="1-based page number, as shown in a PDF viewer.")
    text: str
    char_count: int
    has_text: bool


class ExtractionWarningResponse(BaseModel):
    code: WarningCode
    message: str
    pages: list[int] = Field(description="Affected pages; empty for document-level warnings.")


class ExtractionResponse(BaseModel):
    """Result of the stateless extract endpoint."""

    filename: str
    sha256: str = Field(description="SHA-256 of the uploaded file, identifying this exact version.")
    page_count: int
    total_characters: int
    pages: list[PageResponse]
    warnings: list[ExtractionWarningResponse]


class DocumentSummary(BaseModel):
    """A stored document, without page text."""

    id: uuid.UUID
    filename: str
    sha256: str
    size_bytes: int
    page_count: int
    total_characters: int
    warnings: list[ExtractionWarningResponse]
    created_at: datetime


class DocumentDetail(DocumentSummary):
    """A stored document including the text of every page."""

    pages: list[PageResponse]


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int
