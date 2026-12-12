"""Tests for DocumentService: storing, deduplicating, listing and deleting documents.

These run against the real PostgreSQL test database (``database``/``db_session`` fixtures).
"""

import hashlib
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from leaselens.db.models import Chunk as ChunkRow
from leaselens.db.models import Document, Page
from leaselens.ingestion.chunking import CHUNKER_VERSION
from leaselens.ingestion.errors import NotAPdfError
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import DocumentService
from leaselens.services.errors import DocumentNotFoundError
from leaselens.storage.file_store import LocalFileStore, pdf_key_for
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

LIMITS = UploadLimits(max_bytes=5 * 1024 * 1024, max_pages=50)


@pytest.fixture
def store(tmp_path: Path) -> LocalFileStore:
    return LocalFileStore(tmp_path / "uploads")


@pytest.fixture
def service(db_session: Session, store: LocalFileStore) -> DocumentService:
    return DocumentService(db_session, store)


def _count(session: Session, model: type[Document] | type[Page]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_ingest_stores_document_pages_and_file(
    service: DocumentService, db_session: Session, store: LocalFileStore
) -> None:
    data = make_pdf([*SAMPLE_LEASE_PAGES, ""], image_pages={4})

    result = service.ingest(data, filename="lease.pdf", limits=LIMITS)

    assert result.created
    document = service.get(result.document.id)
    assert document.sha256 == hashlib.sha256(data).hexdigest()
    assert document.size_bytes == len(data)
    assert [p.page_number for p in document.pages] == [1, 2, 3, 4]
    assert document.pages[1].text == SAMPLE_LEASE_PAGES[1]
    assert document.warnings == [
        {"code": "no_text_layer", "message": document.warnings[0]["message"], "pages": [4]}
    ]
    assert store.read(document.storage_key) == data


def test_reuploading_identical_file_returns_existing_document(
    service: DocumentService, db_session: Session
) -> None:
    data = make_pdf(SAMPLE_LEASE_PAGES)

    first = service.ingest(data, filename="lease.pdf", limits=LIMITS)
    second = service.ingest(data, filename="renamed copy.pdf", limits=LIMITS)

    assert not second.created
    assert second.document.id == first.document.id
    assert second.document.filename == "lease.pdf"
    assert _count(db_session, Document) == 1


def test_invalid_upload_stores_nothing(
    service: DocumentService, db_session: Session, tmp_path: Path
) -> None:
    with pytest.raises(NotAPdfError):
        service.ingest(b"not a pdf", filename="lease.pdf", limits=LIMITS)

    assert _count(db_session, Document) == 0
    assert not (tmp_path / "uploads").exists()


def test_failed_database_write_removes_the_saved_file(
    service: DocumentService,
    db_session: Session,
    store: LocalFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = make_pdf(SAMPLE_LEASE_PAGES)

    def failing_commit() -> None:
        raise RuntimeError("simulated database failure")

    monkeypatch.setattr(db_session, "commit", failing_commit)

    with pytest.raises(RuntimeError, match="simulated"):
        service.ingest(data, filename="lease.pdf", limits=LIMITS)

    assert not store.exists(pdf_key_for(hashlib.sha256(data).hexdigest()))


def test_concurrent_duplicate_upload_returns_the_winner(
    database: object, db_session: Session, store: LocalFileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a race: another request stores the file after our duplicate check but before our
    # commit. The unique constraint on sha256 must turn that into "return the existing document".
    data = make_pdf(SAMPLE_LEASE_PAGES)
    other_session = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)()
    winner = DocumentService(other_session, store).ingest(data, filename="a.pdf", limits=LIMITS)
    other_session.close()

    service = DocumentService(db_session, store)
    lookups = iter([None])  # the first duplicate check misses, later ones hit the database
    real_lookup = service._documents.get_by_sha256
    monkeypatch.setattr(
        service._documents, "get_by_sha256", lambda sha: next(lookups, None) or real_lookup(sha)
    )

    result = service.ingest(data, filename="b.pdf", limits=LIMITS)

    assert not result.created
    assert result.document.id == winner.document.id
    assert store.exists(winner.document.storage_key)  # the winner's file must not be removed


def test_get_unknown_document_raises_not_found(service: DocumentService) -> None:
    with pytest.raises(DocumentNotFoundError):
        service.get(uuid.uuid4())


def test_list_documents_paginates_newest_first(service: DocumentService) -> None:
    ids = [
        service.ingest(make_pdf([f"Lease {n}"]), filename=f"{n}.pdf", limits=LIMITS).document.id
        for n in range(3)
    ]

    first_page, total = service.list_documents(limit=2, offset=0)
    second_page, _ = service.list_documents(limit=2, offset=2)

    assert total == 3
    assert [d.id for d in first_page + second_page] == list(reversed(ids))


def test_delete_removes_rows_and_file(
    service: DocumentService, db_session: Session, store: LocalFileStore
) -> None:
    document = service.ingest(
        make_pdf(SAMPLE_LEASE_PAGES), filename="l.pdf", limits=LIMITS
    ).document

    service.delete(document.id)

    assert _count(db_session, Document) == 0
    assert _count(db_session, Page) == 0  # pages removed by ON DELETE CASCADE
    assert not store.exists(document.storage_key)


def test_delete_keeps_document_if_file_removal_fails(
    service: DocumentService,
    db_session: Session,
    store: LocalFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = service.ingest(
        make_pdf(SAMPLE_LEASE_PAGES), filename="l.pdf", limits=LIMITS
    ).document

    def failing_delete(key: str) -> None:
        raise OSError("disk error")

    monkeypatch.setattr(store, "delete", failing_delete)

    with pytest.raises(OSError, match="disk error"):
        service.delete(document.id)

    # Never report a deletion while the lease file is still on disk: the row must still exist.
    assert service.get(document.id).id == document.id


def test_delete_unknown_document_raises_not_found(service: DocumentService) -> None:
    with pytest.raises(DocumentNotFoundError):
        service.delete(uuid.uuid4())


def test_ingest_stores_chunks_in_reading_order(
    service: DocumentService, db_session: Session
) -> None:
    result = service.ingest(make_pdf(SAMPLE_LEASE_PAGES), filename="lease.pdf", limits=LIMITS)

    document, chunks = service.list_chunks(result.document.id)

    assert document.chunker_version == CHUNKER_VERSION
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert [(c.kind, c.section_number) for c in chunks] == [
        ("preamble", None),
        ("clause", "1"),
        ("clause", "2"),
        ("clause", "3"),
    ]
    assert chunks[2].section_title == "Rent"
    assert chunks[2].text == SAMPLE_LEASE_PAGES[1]
    assert (chunks[2].page_start, chunks[2].start_offset) == (2, 0)


def test_unstructured_document_gets_a_warning(service: DocumentService) -> None:
    data = make_pdf(["Just some text without any numbered clauses."])

    document = service.ingest(data, filename="note.pdf", limits=LIMITS).document

    assert [w["code"] for w in document.warnings] == ["no_clause_structure"]


def test_deleting_a_document_deletes_its_chunks(
    service: DocumentService, db_session: Session
) -> None:
    document = service.ingest(
        make_pdf(SAMPLE_LEASE_PAGES), filename="l.pdf", limits=LIMITS
    ).document

    service.delete(document.id)

    assert db_session.scalar(select(func.count()).select_from(ChunkRow)) == 0


def test_list_chunks_for_unknown_document_raises_not_found(service: DocumentService) -> None:
    with pytest.raises(DocumentNotFoundError):
        service.list_chunks(uuid.uuid4())


def test_reprocess_rebuilds_text_and_chunks_in_place(
    db_session: Session, store: LocalFileStore
) -> None:
    from sqlalchemy import text as sql

    from leaselens.db.models import Chunk, LeaseAnalysis
    from leaselens.retrieval.embeddings import HashingEmbedder
    from leaselens.services.embedding_service import EmbeddingService

    embeddings = EmbeddingService(db_session, HashingEmbedder())
    service = DocumentService(db_session, store, embeddings)
    document = service.ingest(
        make_pdf(list(SAMPLE_LEASE_PAGES)), filename="l.pdf", limits=LIMITS
    ).document
    document_id = document.id
    # As if an older extractor had produced different text, with a stale analysis on top.
    db_session.execute(
        sql("UPDATE pages SET text = 'old text' WHERE document_id = :d"), {"d": document_id}
    )
    db_session.execute(
        sql("DELETE FROM chunks WHERE document_id = :d AND chunk_index > 0"), {"d": document_id}
    )
    db_session.add(
        LeaseAnalysis(
            document_id=document_id,
            status="complete",
            model="m",
            prompt_version="v",
            started_at=document.created_at,
        )
    )
    db_session.commit()

    service.reprocess(document_id, limits=LIMITS)
    db_session.expire_all()

    rebuilt = service.get(document_id)
    assert rebuilt.id == document_id
    assert [p.text for p in rebuilt.pages] == list(SAMPLE_LEASE_PAGES)
    assert db_session.query(Chunk).filter_by(document_id=document_id).count() == 4
    assert db_session.query(LeaseAnalysis).filter_by(document_id=document_id).count() == 0
    assert embeddings.statuses([document_id])[document_id] == "complete"
