"""Embedding use-cases: embed a document's chunks, and report how completely it is embedded.

Embedding happens after a document is committed, never inside the upload transaction: if the
model is unavailable, the upload still succeeds, keyword search still works, and the missing
embeddings can be added later (``embed_document`` only embeds what is missing).
"""

import logging
import time
import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy.orm import Session

from leaselens.db.models import Chunk
from leaselens.db.repositories import DocumentRepository, EmbeddingCoverage, EmbeddingRepository
from leaselens.retrieval.embeddings import Embedder
from leaselens.services.errors import DocumentNotFoundError, EmbeddingsUnavailableError

logger = logging.getLogger(__name__)


class EmbeddingStatus(StrEnum):
    COMPLETE = "complete"  # every chunk has an embedding for the configured model
    PARTIAL = "partial"
    MISSING = "missing"
    DISABLED = "disabled"  # embeddings are switched off in the settings


@dataclass(frozen=True, slots=True)
class EmbeddingReport:
    document_id: uuid.UUID
    model: str
    embedded_now: int
    embedded: int
    total: int
    status: EmbeddingStatus


def embedding_text(chunk: Chunk) -> str:
    """The text embedded for a chunk: its clause context, then its text.

    Parts 2+ of a long clause don't contain the clause heading, so without this prefix the
    vector of "(c) ... within 30 days" would not say it is about the security deposit.
    """
    if chunk.section_number and chunk.section_title:
        heading = f"Section {chunk.section_number}: {chunk.section_title}"
    elif chunk.section_number:
        heading = f"Section {chunk.section_number}"
    else:
        heading = chunk.section_title or ""
    return f"{heading}\n\n{chunk.text}" if heading else chunk.text


def status_of(coverage: EmbeddingCoverage | None) -> EmbeddingStatus:
    if coverage is None or coverage.embedded == coverage.total:  # None: no chunks to embed
        return EmbeddingStatus.COMPLETE
    return EmbeddingStatus.MISSING if coverage.embedded == 0 else EmbeddingStatus.PARTIAL


class EmbeddingService:
    """One instance per request. ``embedder`` is ``None`` when embeddings are switched off."""

    def __init__(self, session: Session, embedder: Embedder | None) -> None:
        self._session = session
        self._documents = DocumentRepository(session)
        self._embeddings = EmbeddingRepository(session)
        self._embedder = embedder

    @property
    def enabled(self) -> bool:
        return self._embedder is not None

    def statuses(self, document_ids: list[uuid.UUID]) -> dict[uuid.UUID, EmbeddingStatus]:
        if self._embedder is None:
            return dict.fromkeys(document_ids, EmbeddingStatus.DISABLED)
        coverage = self._embeddings.coverage(document_ids, self._embedder.model_id)
        return {doc_id: status_of(coverage.get(doc_id)) for doc_id in document_ids}

    def embed_document(self, document_id: uuid.UUID) -> EmbeddingReport:
        """Embed the chunks of the document that have no embedding yet, and commit.

        Raises:
            DocumentNotFoundError: no document with this id.
            EmbeddingsUnavailableError: embeddings are switched off.
            EmbeddingError: the model could not be loaded or failed (nothing is stored).
        """
        if self._embedder is None:
            raise EmbeddingsUnavailableError(
                "Embeddings are switched off (LEASELENS_EMBEDDING_PROVIDER=none)."
            )
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")

        model = self._embedder.model_id
        missing = self._embeddings.chunks_missing(document_id, model)
        if missing:
            started = time.perf_counter()
            try:
                vectors = self._embedder.embed_documents([embedding_text(c) for c in missing])
                self._embeddings.add(
                    model, dict(zip([c.id for c in missing], vectors, strict=True))
                )
                self._session.commit()
            except Exception:
                self._session.rollback()
                raise
            logger.info(
                "Embedded %d chunks of document id=%s with %s in %.0f ms",
                len(missing),
                document_id,
                model,
                (time.perf_counter() - started) * 1000,
            )

        coverage = self._embeddings.coverage([document_id], model).get(document_id)
        embedded, total = coverage if coverage else (0, 0)
        return EmbeddingReport(
            document_id=document_id,
            model=model,
            embedded_now=len(missing),
            embedded=embedded,
            total=total,
            status=status_of(coverage),
        )
