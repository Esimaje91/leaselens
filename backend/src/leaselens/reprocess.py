"""Rebuild stored documents from their PDFs after the extractor or chunker changes.

    uv run python -m leaselens.reprocess --all          # every document
    uv run python -m leaselens.reprocess <id> [<id>...]

Uses the same settings as the app (backend/.env). Document ids stay the same; saved analyses are
deleted (they described the old text) and embeddings are recreated.
"""

import argparse
import sys
import uuid

from leaselens.core.config import get_settings
from leaselens.core.logging import configure_logging
from leaselens.db.repositories import DocumentRepository
from leaselens.db.session import create_db_engine, create_session_factory
from leaselens.ingestion.validation import UploadLimits
from leaselens.retrieval.providers import build_embedder
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.storage.file_store import LocalFileStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m leaselens.reprocess", description=__doc__)
    parser.add_argument("ids", nargs="*", type=uuid.UUID)
    parser.add_argument("--all", action="store_true", help="every stored document")
    args = parser.parse_args(argv)
    if not args.all and not args.ids:
        parser.error("give document ids, or --all")

    settings = get_settings()
    configure_logging("WARNING")
    limits = UploadLimits(max_bytes=settings.max_upload_bytes, max_pages=settings.max_pages)
    session_factory = create_session_factory(
        create_db_engine(settings.database_url.get_secret_value())
    )
    embedder = build_embedder(settings)
    with session_factory() as session:
        service = DocumentService(
            session, LocalFileStore(settings.storage_dir), EmbeddingService(session, embedder)
        )
        ids = args.ids or [
            d.id for d in DocumentRepository(session).list_page(limit=10_000, offset=0)
        ]
        for document_id in ids:
            document = service.reprocess(document_id, limits=limits)
            chunks = len(document.chunks)
            print(f"reprocessed {document_id} ({document.page_count} pages, {chunks} chunks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
