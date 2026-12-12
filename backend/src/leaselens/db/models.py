"""ORM models: how documents are stored in PostgreSQL.

These are persistence models, separate from both the ingestion dataclasses (pipeline output) and the
API schemas (public contract). The service layer converts between them.
"""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from leaselens.db.base import Base

# PostgreSQL text-search configuration for lease text: English stopwords and Snowball stemming.
# Must match the configuration used to parse queries (see ChunkSearchRepository).
TEXT_SEARCH_CONFIG = "english"

# Searchable terms of a chunk. Title words are weighted 'A' and body words 'D', so a keyword
# ranker can tell where each occurrence is. The title also appears in the body text, so title
# words get both an 'A' and a 'D' occurrence.
_CHUNK_SEARCH_VECTOR = (
    f"setweight(to_tsvector('{TEXT_SEARCH_CONFIG}', coalesce(section_title, '')), 'A') || "
    f"setweight(to_tsvector('{TEXT_SEARCH_CONFIG}', text), 'D')"
)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Content fingerprint: identifies this exact file and makes re-uploads idempotent.
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int]
    page_count: Mapped[int]
    total_characters: Mapped[int]
    # Extraction warnings, e.g. [{"code": "no_text_layer", "message": "...", "pages": [3]}]
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # Key of the original PDF in the file store.
    storage_key: Mapped[str] = mapped_column(String(255))
    # Which chunking algorithm produced this document's chunks; NULL if never chunked.
    # Lets us find documents to re-chunk when the algorithm improves.
    chunker_version: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    pages: Mapped[list["Page"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,  # let the database's ON DELETE CASCADE remove pages
        order_by="Page.page_number",
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Chunk.chunk_index",
    )

    __table_args__ = (
        CheckConstraint("page_count >= 1", name="page_count_positive"),
        CheckConstraint("size_bytes >= 1", name="size_bytes_positive"),
    )


class Page(Base):
    __tablename__ = "pages"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    page_number: Mapped[int] = mapped_column(primary_key=True)  # 1-based
    text: Mapped[str] = mapped_column(Text)
    image_count: Mapped[int]

    document: Mapped[Document] = relationship(back_populates="pages")

    __table_args__ = (CheckConstraint("page_number >= 1", name="page_number_positive"),)


class Chunk(Base):
    """A clause-sized piece of a document's text, with exact provenance in its pages."""

    __tablename__ = "chunks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    chunk_index: Mapped[int]  # 0-based position within the document
    kind: Mapped[str] = mapped_column(String(16))  # preamble | clause | text
    section_number: Mapped[str | None] = mapped_column(String(16))
    section_title: Mapped[str | None] = mapped_column(String(255))
    part: Mapped[int]
    part_count: Mapped[int]
    page_start: Mapped[int]
    start_offset: Mapped[int]
    page_end: Mapped[int]
    end_offset: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    # Computed by PostgreSQL on insert/update (a STORED generated column), so it can never be
    # out of date with the text. Deferred: only keyword search reads it.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed(_CHUNK_SEARCH_VECTOR, persisted=True), deferred=True
    )

    document: Mapped[Document] = relationship(back_populates="chunks")

    __table_args__ = (
        # Also serves as the index for "all chunks of a document, in order".
        UniqueConstraint("document_id", "chunk_index", name="uq_chunks_document_id_chunk_index"),
        CheckConstraint("kind IN ('preamble', 'clause', 'text')", name="kind_valid"),
        CheckConstraint("part >= 1 AND part <= part_count", name="part_in_range"),
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="pages_ordered"),
        CheckConstraint("start_offset >= 0 AND end_offset >= 0", name="offsets_non_negative"),
    )


class ChunkEmbedding(Base):
    """A chunk's embedding under one model.

    Keyed by (chunk, model) so vectors from several models can coexist, e.g. to compare models
    on the same leases. The column has no fixed dimension: searches always filter by model, and
    an exact scan over one lease's ~50 vectors needs no (dimension-bound) vector index.
    """

    __tablename__ = "chunk_embeddings"

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(128), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LeaseAnalysis(Base):
    """The latest analysis of a document (one per document; re-running replaces it)."""

    __tablename__ = "lease_analyses"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16))  # running | complete | failed
    model: Mapped[str] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(32))
    # AnalysisResult as JSON (leaselens.analysis.schema), once complete.
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # AnalysisProgress as JSON while running (which step it is on), for the interface.
    progress: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("status IN ('running', 'complete', 'failed')", name="status_valid"),
    )


class QuestionRecord(Base):
    """A question asked about a document and the answer given, so history survives a reload.
    Stored locally like the lease itself, and deleted with it."""

    __tablename__ = "questions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    question: Mapped[str] = mapped_column(Text)
    # The QuestionResponse exactly as it was returned (citations included).
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The user's rating of the answer ("up"/"down"), and an optional note on what was wrong.
    feedback: Mapped[str | None] = mapped_column(String(4))
    feedback_note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (CheckConstraint("feedback IN ('up', 'down')", name="ck_questions_feedback"),)
