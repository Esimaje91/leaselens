"""Data access for documents.

Repositories issue queries but never commit: the service decides where a transaction begins and
ends, so one use-case is one transaction.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from leaselens.db.models import Chunk, Document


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
