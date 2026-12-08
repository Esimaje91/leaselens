"""Tests for byte-level checks and PDF opening."""

from collections.abc import Callable
from typing import Any

import pymupdf
import pytest

from leaselens.ingestion.errors import (
    CorruptPdfError,
    EmptyFileError,
    EncryptedPdfError,
    FileTooLargeError,
    NotAPdfError,
    TooManyPagesError,
)
from leaselens.ingestion.validation import UploadLimits, check_file_bytes, open_pdf
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

LIMITS = UploadLimits(max_bytes=1024 * 1024, max_pages=10)


class TestCheckFileBytes:
    def test_accepts_valid_pdf(self) -> None:
        check_file_bytes(make_pdf(SAMPLE_LEASE_PAGES), LIMITS)

    def test_rejects_empty_file(self) -> None:
        with pytest.raises(EmptyFileError):
            check_file_bytes(b"", LIMITS)

    def test_rejects_oversized_file(self) -> None:
        with pytest.raises(FileTooLargeError, match="1 MB"):
            check_file_bytes(b"%PDF-" + b"0" * LIMITS.max_bytes, LIMITS)

    def test_rejects_non_pdf_even_if_named_pdf(self) -> None:
        with pytest.raises(NotAPdfError):
            check_file_bytes(b"This is a text file pretending to be lease.pdf", LIMITS)

    def test_accepts_signature_after_leading_junk(self) -> None:
        check_file_bytes(b"\x00" * 100 + b"%PDF-1.7\n", LIMITS)

    def test_rejects_signature_beyond_search_window(self) -> None:
        with pytest.raises(NotAPdfError):
            check_file_bytes(b"\x00" * 2000 + b"%PDF-1.7\n", LIMITS)


class TestOpenPdf:
    def test_opens_valid_pdf_and_closes_it_afterwards(self) -> None:
        with open_pdf(make_pdf(SAMPLE_LEASE_PAGES), LIMITS) as document:
            assert document.page_count == 3
        assert document.is_closed

    def test_rejects_malformed_pdf(self) -> None:
        with pytest.raises(CorruptPdfError), open_pdf(b"%PDF-1.7\n" + b"x" * 500, LIMITS):
            pass

    def test_rejects_pdf_requiring_password(self) -> None:
        data = make_pdf(SAMPLE_LEASE_PAGES, user_password="secret")
        with pytest.raises(EncryptedPdfError), open_pdf(data, LIMITS):
            pass

    def test_allows_owner_password_only(self) -> None:
        data = make_pdf(SAMPLE_LEASE_PAGES, owner_password="owner-only")
        with open_pdf(data, LIMITS) as document:
            assert document.page_count == 3

    def test_rejects_too_many_pages(self) -> None:
        data = make_pdf(SAMPLE_LEASE_PAGES)
        with (
            pytest.raises(TooManyPagesError, match="3 pages; the limit is 2"),
            open_pdf(data, UploadLimits(max_bytes=LIMITS.max_bytes, max_pages=2)),
        ):
            pass

    def test_document_is_closed_when_validation_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A rejected document must not leak MuPDF resources: spy on pymupdf.open to capture it.
        opened: list[pymupdf.Document] = []
        real_open: Callable[..., pymupdf.Document] = pymupdf.open

        def spy_open(*args: Any, **kwargs: Any) -> pymupdf.Document:
            document = real_open(*args, **kwargs)
            opened.append(document)
            return document

        data = make_pdf(SAMPLE_LEASE_PAGES)  # build before spying: make_pdf opens a document too
        monkeypatch.setattr(pymupdf, "open", spy_open)
        with (
            pytest.raises(TooManyPagesError),
            open_pdf(data, UploadLimits(max_bytes=LIMITS.max_bytes, max_pages=1)),
        ):
            pass

        assert len(opened) == 1
        assert opened[0].is_closed
