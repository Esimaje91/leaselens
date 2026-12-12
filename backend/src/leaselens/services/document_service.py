"""Document use-cases: orchestration between validation, extraction, storage and the database.

The service knows nothing about HTTP; it takes bytes and returns domain or ORM objects, so it can be
reused from a CLI, a background worker, or the evaluation harness.

Privacy: leases contain personal information. Logs identify documents by id or a short SHA-256
prefix, never by filename or text content.
"""

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from leaselens.db.models import Chunk as ChunkRow
from leaselens.db.models import Document, LeaseAnalysis, Page
from leaselens.db.repositories import DocumentRepository
from leaselens.ingestion.chunking import CHUNKER_VERSION, ChunkingResult, chunk_document
from leaselens.ingestion.models import ExtractedDocument
from leaselens.ingestion.pdf_extractor import detect_warnings, extract_pages
from leaselens.ingestion.validation import UploadLimits, check_file_bytes, open_pdf
from leaselens.retrieval.embeddings import EmbeddingError
from leaselens.services.embedding_service import EmbeddingService, EmbeddingStatus
from leaselens.services.errors import DocumentNotFoundError, PageNotFoundError
from leaselens.services.highlight import Highlight, highlight_range
from leaselens.storage.file_store import FileStore, pdf_key_for

logger = logging.getLogger(__name__)


def extract_pdf_document(data: bytes, *, filename: str, limits: UploadLimits) -> ExtractedDocument:
    """Validate ``data`` as a PDF and extract its text page by page. Stores nothing.

    Raises:
        DocumentError (subclasses): the file is not a processable PDF.
        ExtractionError: the PDF opened but extraction failed.
    """
    check_file_bytes(data, limits)
    return _extract(data, sha256=_sha256(data), filename=filename, limits=limits)


@dataclass(frozen=True, slots=True)
class IngestResult:
    document: Document
    created: bool  # False when an identical file had already been uploaded


class DocumentService:
    """Use-cases for stored documents. One instance per request (it holds the request's session)."""

    def __init__(
        self,
        session: Session,
        file_store: FileStore,
        embeddings: EmbeddingService | None = None,
    ) -> None:
        self._session = session
        self._documents = DocumentRepository(session)
        self._file_store = file_store
        self._embeddings = embeddings

    def ingest(self, data: bytes, *, filename: str, limits: UploadLimits) -> IngestResult:
        """Validate, extract, chunk and store a PDF. Uploading an identical file again is a no-op.

        Order of operations: the file is written first, then the database row. If the database
        write fails, the file is removed again, unless another request stored the same file
        concurrently and now relies on it.
        """
        check_file_bytes(data, limits)
        sha256 = _sha256(data)

        existing = self._documents.get_by_sha256(sha256)
        if existing is not None:
            logger.info("Duplicate upload of document id=%s; returning existing", existing.id)
            self._embed_after_ingest(existing.id)  # fills in embeddings an earlier upload missed
            return IngestResult(document=existing, created=False)

        extracted = _extract(data, sha256=sha256, filename=filename, limits=limits)
        chunking = chunk_document(extracted.pages)
        storage_key = pdf_key_for(sha256)
        self._file_store.save(storage_key, data)

        document = _to_orm(
            extracted, chunking=chunking, size_bytes=len(data), storage_key=storage_key
        )
        try:
            self._documents.add(document)
            self._session.commit()
        except IntegrityError:
            # Lost a race: another request stored the same file between our check and commit.
            self._session.rollback()
            winner = self._documents.get_by_sha256(sha256)
            if winner is None:
                self._discard_unreferenced_file(storage_key)
                raise
            self._embed_after_ingest(winner.id)
            return IngestResult(document=winner, created=False)
        except Exception:
            self._session.rollback()
            self._discard_unreferenced_file(storage_key)
            raise

        logger.info(
            "Stored document id=%s sha256=%s chunks=%d",
            document.id,
            sha256[:12],
            len(chunking.chunks),
        )
        self._embed_after_ingest(document.id)
        return IngestResult(document=document, created=True)

    def embedding_statuses(self, document_ids: list[uuid.UUID]) -> dict[uuid.UUID, EmbeddingStatus]:
        if self._embeddings is None:
            return dict.fromkeys(document_ids, EmbeddingStatus.DISABLED)
        return self._embeddings.statuses(document_ids)

    def _embed_after_ingest(self, document_id: uuid.UUID) -> None:
        """Embed the stored document's chunks. A model failure does not fail the upload: the
        document is already committed and keyword search works without embeddings. The failure
        is logged, and the response's embedding_status shows the document is not embedded."""
        if self._embeddings is None or not self._embeddings.enabled:
            return
        try:
            self._embeddings.embed_document(document_id)
        except EmbeddingError:
            logger.warning(
                "Document id=%s stored but not embedded; semantic search is unavailable for it "
                "until POST /documents/%s/embeddings succeeds",
                document_id,
                document_id,
                exc_info=True,
            )

    def get(self, document_id: uuid.UUID) -> Document:
        document = self._documents.get(document_id, with_pages=True)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        return document

    def reprocess(self, document_id: uuid.UUID, *, limits: UploadLimits) -> Document:
        """Rebuild a stored document's pages, chunks and embeddings from its stored PDF, keeping
        its id (so links keep working). Use after the extractor or chunker changes. Its saved
        analysis described the old text, so it is deleted; summarise again to recreate it.
        """
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        data = self._file_store.read(document.storage_key)
        extracted = _extract(
            data, sha256=document.sha256, filename=document.filename, limits=limits
        )
        chunking = chunk_document(extracted.pages)
        try:
            # Delete before inserting: the new rows reuse the same page numbers and chunk indexes.
            # Chunk deletion cascades to embeddings in the database.
            self._session.execute(delete(Page).where(Page.document_id == document_id))
            self._session.execute(delete(ChunkRow).where(ChunkRow.document_id == document_id))
            self._session.execute(
                delete(LeaseAnalysis).where(LeaseAnalysis.document_id == document_id)
            )
            self._session.flush()
            self._session.expire(document, ["pages", "chunks"])
            document.page_count = extracted.page_count
            document.total_characters = extracted.total_characters
            document.warnings = _warnings(extracted, chunking)
            document.chunker_version = CHUNKER_VERSION
            document.pages = _page_rows(extracted)
            document.chunks = _chunk_rows(chunking)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        logger.info(
            "Reprocessed document id=%s: %d pages, %d chunks",
            document_id,
            extracted.page_count,
            len(chunking.chunks),
        )
        self._embed_after_ingest(document_id)
        return document

    def read_file(self, document_id: uuid.UUID) -> tuple[Document, bytes]:
        """The stored original PDF."""
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        return document, self._file_store.read(document.storage_key)

    def highlight(
        self, document_id: uuid.UUID, page_number: int, start: int, end: int, limits: UploadLimits
    ) -> Highlight:
        """Rectangles on the PDF page covering characters ``start:end`` of the stored page text.

        Raises:
            DocumentNotFoundError, PageNotFoundError, InvalidTextRangeError,
            StoredTextMismatchError.
        """
        document = self._documents.get(document_id, with_pages=True)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        stored = {p.page_number: p.text for p in document.pages}
        if page_number not in stored:
            raise PageNotFoundError(f"The document has no page {page_number}.")
        with open_pdf(self._file_store.read(document.storage_key), limits) as pdf:
            return highlight_range(pdf, page_number, stored[page_number], start, end)

    def list_chunks(self, document_id: uuid.UUID) -> tuple[Document, list[ChunkRow]]:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        return document, self._documents.list_chunks(document_id)

    def list_documents(self, *, limit: int, offset: int) -> tuple[list[Document], int]:
        return self._documents.list_page(limit=limit, offset=offset), self._documents.count()

    def delete(self, document_id: uuid.UUID) -> None:
        """Delete the document's rows and its stored file.

        The row deletion is flushed (not committed) first, then the file is removed, then the
        transaction commits. If removing the file fails, the transaction is rolled back, so we
        never report a deletion while the lease file is still on disk.
        """
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        try:
            self._documents.delete(document)
            self._session.flush()
            self._file_store.delete(document.storage_key)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        logger.info("Deleted document id=%s", document_id)

    def _discard_unreferenced_file(self, storage_key: str) -> None:
        sha256 = storage_key.removesuffix(".pdf")
        try:
            if self._documents.get_by_sha256(sha256) is None:
                self._file_store.delete(storage_key)
        except Exception:
            # Don't mask the original error; an orphaned file is logged for cleanup.
            logger.exception("Could not clean up stored file for sha256=%s", sha256[:12])


def _extract(data: bytes, *, sha256: str, filename: str, limits: UploadLimits) -> ExtractedDocument:
    started = time.perf_counter()
    with open_pdf(data, limits) as pdf:
        pages = extract_pages(pdf)
        was_repaired = bool(pdf.is_repaired)

    document = ExtractedDocument(
        filename=filename,
        sha256=sha256,
        pages=pages,
        warnings=detect_warnings(pages, was_repaired=was_repaired),
    )
    logger.info(
        "Extracted document sha256=%s pages=%d chars=%d warnings=%s in %.0f ms",
        sha256[:12],
        document.page_count,
        document.total_characters,
        [w.code.value for w in document.warnings],
        (time.perf_counter() - started) * 1000,
    )
    return document


def _to_orm(
    extracted: ExtractedDocument, *, chunking: ChunkingResult, size_bytes: int, storage_key: str
) -> Document:
    return Document(
        sha256=extracted.sha256,
        filename=extracted.filename,
        size_bytes=size_bytes,
        page_count=extracted.page_count,
        total_characters=extracted.total_characters,
        warnings=_warnings(extracted, chunking),
        storage_key=storage_key,
        chunker_version=CHUNKER_VERSION,
        pages=_page_rows(extracted),
        chunks=_chunk_rows(chunking),
    )


def _warnings(extracted: ExtractedDocument, chunking: ChunkingResult) -> list[dict[str, Any]]:
    return [
        {"code": w.code.value, "message": w.message, "pages": list(w.pages)}
        for w in (*extracted.warnings, *chunking.warnings)
    ]


def _page_rows(extracted: ExtractedDocument) -> list[Page]:
    return [
        Page(page_number=p.page_number, text=p.text, image_count=p.image_count)
        for p in extracted.pages
    ]


def _chunk_rows(chunking: ChunkingResult) -> list[ChunkRow]:
    return [
        ChunkRow(
            chunk_index=c.index,
            kind=c.kind.value,
            section_number=c.section_number,
            section_title=c.section_title,
            part=c.part,
            part_count=c.part_count,
            page_start=c.page_start,
            start_offset=c.start_offset,
            page_end=c.page_end,
            end_offset=c.end_offset,
            text=c.text,
        )
        for c in chunking.chunks
    ]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
