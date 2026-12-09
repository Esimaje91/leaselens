"""Data access for documents.

Repositories issue queries but never commit: the service decides where a transaction begins and
ends, so one use-case is one transaction.
"""

import uuid
from typing import NamedTuple

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from leaselens.db.models import TEXT_SEARCH_CONFIG, Chunk, Document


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
