"""Tests for the document extraction use-case."""

import hashlib
import logging

import pytest

from leaselens.ingestion.errors import NotAPdfError
from leaselens.ingestion.models import WarningCode
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import extract_pdf_document
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

LIMITS = UploadLimits(max_bytes=5 * 1024 * 1024, max_pages=50)


def test_extracts_document_with_metadata() -> None:
    data = make_pdf(SAMPLE_LEASE_PAGES)

    document = extract_pdf_document(data, filename="lease.pdf", limits=LIMITS)

    assert document.filename == "lease.pdf"
    assert document.sha256 == hashlib.sha256(data).hexdigest()
    assert document.page_count == 3
    assert document.total_characters == sum(len(text) for text in SAMPLE_LEASE_PAGES)
    assert document.warnings == ()


def test_reports_scanned_page() -> None:
    data = make_pdf([SAMPLE_LEASE_PAGES[0], ""], image_pages={2})

    document = extract_pdf_document(data, filename="lease.pdf", limits=LIMITS)

    assert [(w.code, w.pages) for w in document.warnings] == [(WarningCode.NO_TEXT_LAYER, (2,))]


def test_truncated_pdf_is_flagged_as_repaired() -> None:
    # MuPDF silently reconstructs damaged files; the user must be told it isn't whole.
    data = make_pdf(SAMPLE_LEASE_PAGES)
    truncated = data[: len(data) // 2]

    document = extract_pdf_document(truncated, filename="lease.pdf", limits=LIMITS)

    assert WarningCode.PDF_REPAIRED in {w.code for w in document.warnings}


def test_validation_errors_propagate() -> None:
    with pytest.raises(NotAPdfError):
        extract_pdf_document(b"plain text", filename="lease.pdf", limits=LIMITS)


def test_logs_never_contain_lease_text_or_filename(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    extract_pdf_document(make_pdf(SAMPLE_LEASE_PAGES), filename="Jane Doe lease.pdf", limits=LIMITS)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Extracted document" in logged
    assert "Jane Doe" not in logged
    assert "Security Deposit" not in logged
