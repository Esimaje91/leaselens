"""API schemas for document endpoints."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from leaselens.ingestion.models import ChunkKind, WarningCode
from leaselens.services.embedding_service import EmbeddingStatus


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
    chunker_version: str | None = Field(
        description="Algorithm that produced this document's chunks; null if never chunked."
    )
    embedding_status: EmbeddingStatus = Field(
        description="Whether every chunk has an embedding for the configured model, which "
        "semantic and hybrid search need. 'missing'/'partial': run POST /documents/{id}/embeddings."
    )
    created_at: datetime


class DocumentDetail(DocumentSummary):
    """A stored document including the text of every page."""

    pages: list[PageResponse]


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


class ChunkResponse(BaseModel):
    """A clause-sized piece of the lease, with where it came from."""

    index: int
    kind: ChunkKind
    section_number: str | None = Field(description='As numbered in the lease, e.g. "13" or "IV".')
    section_title: str | None
    part: int = Field(ge=1, description="Long clauses are split into parts, numbered from 1.")
    part_count: int
    page_start: int
    start_offset: int = Field(description="Character offset in page_start's text.")
    page_end: int
    end_offset: int = Field(description="Character offset (exclusive) in page_end's text.")
    char_count: int
    text: str = Field(description="Chunk text, without repeated page headers/footers.")


class ChunkList(BaseModel):
    document_id: uuid.UUID
    chunker_version: str | None
    items: list[ChunkResponse]


class EmbeddingReportResponse(BaseModel):
    document_id: uuid.UUID
    model: str = Field(description="Embedding model, e.g. 'BAAI/bge-small-en-v1.5'.")
    embedded_now: int = Field(description="Chunks embedded by this request.")
    embedded_chunks: int
    total_chunks: int
    status: EmbeddingStatus


class HighlightRect(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class HighlightResponse(BaseModel):
    page: int
    width: float = Field(
        description="Page width in PDF points; scale rects by rendered width / this."
    )
    height: float
    rects: list[HighlightRect] = Field(description="One rectangle per line the range touches.")
    exact: bool = Field(description="False if any rectangle is an estimate.")
