"""Data access for documents.

Repositories issue queries but never commit: the service decides where a transaction begins and
ends, so one use-case is one transaction.
"""

import uuid
from typing import NamedTuple

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from leaselens.db.models import (
    TEXT_SEARCH_CONFIG,
    Chunk,
    ChunkEmbedding,
    Document,
    LeaseAnalysis,
    QuestionRecord,
)


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, document: Document) -> None:
        self._session.add(document)

    def get(self, document_id: uuid.UUID, *, with_pages: bool = False) -> Document | None:
        options = [selectinload(Document.pages)] if with_pages else []
        return self._session.get(Document, document_id, options=options)

    def get_by_sha256(self, sha256: str) -> Document | None:
        return self._session.scalar(select(Document).where(Document.sha256 == sha256))

    def list_page(self, *, limit: int, offset: int) -> list[Document]:
        query = (
            select(Document)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(query))

    def list_chunks(self, document_id: uuid.UUID) -> list[Chunk]:
        query = select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index)
        return list(self._session.scalars(query))

    def count(self) -> int:
        return self._session.scalar(select(func.count()).select_from(Document)) or 0

    def delete(self, document: Document) -> None:
        self._session.delete(document)


class TermOccurrences(NamedTuple):
    """One search term of one chunk: its weight label ('A' title, 'D' body) per occurrence."""

    chunk_id: uuid.UUID
    lexeme: str
    weights: list[str]


class ChunkSearchRepository:
    """Text-search queries. PostgreSQL does the language work (tokenising, stopwords, stemming);
    ranking happens in Python (see leaselens.retrieval.keyword)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def query_lexemes(self, query: str) -> list[str]:
        """The distinct search terms of ``query``, normalised exactly as chunk text is."""
        rows = self._session.execute(
            text("SELECT lexeme FROM unnest(to_tsvector(CAST(:config AS regconfig), :query))"),
            {"config": TEXT_SEARCH_CONFIG, "query": query},
        )
        return list(rows.scalars())

    def term_occurrences(self, document_id: uuid.UUID) -> list[TermOccurrences]:
        """Every term of every chunk of the document. Chunks without any terms are absent."""
        rows = self._session.execute(
            text(
                "SELECT c.id, t.lexeme, t.weights "
                "FROM chunks AS c "
                "CROSS JOIN LATERAL unnest(c.search_vector) AS t(lexeme, positions, weights) "
                "WHERE c.document_id = :document_id"
            ),
            {"document_id": document_id},
        )
        return [TermOccurrences(*row) for row in rows]


class EmbeddingCoverage(NamedTuple):
    embedded: int
    total: int


class EmbeddingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def chunks_missing(self, document_id: uuid.UUID, model: str) -> list[Chunk]:
        """The document's chunks without an embedding for ``model``, in reading order."""
        embedded = select(ChunkEmbedding.chunk_id).where(ChunkEmbedding.model == model)
        query = (
            select(Chunk)
            .where(Chunk.document_id == document_id, Chunk.id.not_in(embedded))
            .order_by(Chunk.chunk_index)
        )
        return list(self._session.scalars(query))

    def add(self, model: str, vectors: dict[uuid.UUID, list[float]]) -> None:
        """Insert embeddings; ones that already exist (e.g. a concurrent request stored them
        first) are left unchanged, so embedding a document twice is harmless."""
        if not vectors:
            return
        rows = [{"chunk_id": cid, "model": model, "embedding": v} for cid, v in vectors.items()]
        self._session.execute(insert(ChunkEmbedding).on_conflict_do_nothing(), rows)

    def coverage(
        self, document_ids: list[uuid.UUID], model: str
    ) -> dict[uuid.UUID, EmbeddingCoverage]:
        """Embedded and total chunk counts per document. Documents without chunks are absent."""
        if not document_ids:
            return {}
        query = (
            select(Chunk.document_id, func.count(ChunkEmbedding.chunk_id), func.count())
            .select_from(Chunk)
            .outerjoin(
                ChunkEmbedding,
                (ChunkEmbedding.chunk_id == Chunk.id) & (ChunkEmbedding.model == model),
            )
            .where(Chunk.document_id.in_(document_ids))
            .group_by(Chunk.document_id)
        )
        return {
            doc: EmbeddingCoverage(emb, total) for doc, emb, total in self._session.execute(query)
        }

    def nearest(
        self, document_id: uuid.UUID, model: str, query_vector: list[float], *, limit: int
    ) -> list[tuple[uuid.UUID, float]]:
        """The document's chunks closest to ``query_vector``: ``(chunk id, cosine similarity)``,
        most similar first. An exact scan; ties broken by reading order."""
        distance = ChunkEmbedding.embedding.cosine_distance(query_vector)
        query = (
            select(Chunk.id, 1 - distance)
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == Chunk.id)
            .where(Chunk.document_id == document_id, ChunkEmbedding.model == model)
            .order_by(distance, Chunk.chunk_index)
            .limit(limit)
        )
        return [
            (chunk_id, float(similarity)) for chunk_id, similarity in self._session.execute(query)
        ]


class AnalysisRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_for_document(self, document_id: uuid.UUID) -> LeaseAnalysis | None:
        return self._session.scalar(
            select(LeaseAnalysis).where(LeaseAnalysis.document_id == document_id)
        )

    def get(self, analysis_id: uuid.UUID) -> LeaseAnalysis | None:
        return self._session.get(LeaseAnalysis, analysis_id)

    def add(self, analysis: LeaseAnalysis) -> None:
        self._session.add(analysis)


class QuestionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: QuestionRecord) -> None:
        self._session.add(record)

    def get(self, document_id: uuid.UUID, question_id: uuid.UUID) -> QuestionRecord | None:
        record = self._session.get(QuestionRecord, question_id)
        return record if record is not None and record.document_id == document_id else None

    def with_feedback(self, feedback: str) -> list[QuestionRecord]:
        query = (
            select(QuestionRecord)
            .where(QuestionRecord.feedback == feedback)
            .order_by(QuestionRecord.created_at, QuestionRecord.id)
        )
        return list(self._session.scalars(query))

    def list_for_document(self, document_id: uuid.UUID) -> list[QuestionRecord]:
        query = (
            select(QuestionRecord)
            .where(QuestionRecord.document_id == document_id)
            .order_by(QuestionRecord.created_at, QuestionRecord.id)
        )
        return list(self._session.scalars(query))

    def delete_for_document(self, document_id: uuid.UUID) -> int:
        result = self._session.execute(
            delete(QuestionRecord).where(QuestionRecord.document_id == document_id)
        )
        return int(getattr(result, "rowcount", 0) or 0)
