"""API schemas for document endpoints."""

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
    filename: str
    sha256: str = Field(description="SHA-256 of the uploaded file, identifying this exact version.")
    page_count: int
    total_characters: int
    pages: list[PageResponse]
    warnings: list[ExtractionWarningResponse]
