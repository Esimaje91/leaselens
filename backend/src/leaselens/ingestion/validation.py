"""Validation of uploaded files before and while opening them as PDFs.

Validation happens in two stages:

1. ``check_file_bytes``: cheap checks on raw bytes (empty, size, PDF signature), with no parsing.
2. ``open_pdf``: parse with MuPDF, then check encryption and page count. It is a context manager so
   the validated document is reused for extraction (no second parse) and is always closed.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import pymupdf

from leaselens.ingestion.errors import (
    CorruptPdfError,
    EmptyFileError,
    EncryptedPdfError,
    FileTooLargeError,
    NotAPdfError,
    TooManyPagesError,
)

logger = logging.getLogger(__name__)

PDF_SIGNATURE = b"%PDF-"
# Real-world readers accept the signature anywhere in the first 1024 bytes
# (some generators prepend junk).
SIGNATURE_SEARCH_WINDOW = 1024


@dataclass(frozen=True, slots=True)
class UploadLimits:
    max_bytes: int
    max_pages: int


def check_file_bytes(data: bytes, limits: UploadLimits) -> None:
    """Reject files that are empty, too large, or not PDFs, without parsing them.

    The PDF check uses the file's content, not its name or declared content type, which the
    client controls.
    """
    if not data:
        raise EmptyFileError("The uploaded file is empty.")
    if len(data) > limits.max_bytes:
        raise FileTooLargeError.for_limit(limits.max_bytes)
    if PDF_SIGNATURE not in data[:SIGNATURE_SEARCH_WINDOW]:
        raise NotAPdfError("The uploaded file is not a PDF.")


@contextmanager
def open_pdf(data: bytes, limits: UploadLimits) -> Iterator[pymupdf.Document]:
    """Open ``data`` as a PDF and check that its contents can be processed.

    Raises:
        CorruptPdfError: MuPDF cannot parse the file, or it has no pages.
        EncryptedPdfError: a password is required to open the file.
        TooManyPagesError: the document exceeds ``limits.max_pages``.
    """
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise CorruptPdfError("The PDF is damaged or malformed and could not be read.") from exc
    finally:
        _log_mupdf_messages()

    try:
        # needs_pass is only true when a *user* password is required to open the file. Owner-only
        # passwords (which just restrict printing or copying) don't block text extraction.
        if document.needs_pass:
            raise EncryptedPdfError(
                "The PDF is password-protected. Please upload a version without a password."
            )
        if document.page_count == 0:
            raise CorruptPdfError("The PDF contains no pages.")
        if document.page_count > limits.max_pages:
            raise TooManyPagesError(
                f"The PDF has {document.page_count} pages; the limit is {limits.max_pages}."
            )
        yield document
    finally:
        document.close()


def _log_mupdf_messages() -> None:
    """Route MuPDF's buffered warnings to our logs (they are diagnostic, not user-facing)."""
    messages = pymupdf.TOOLS.mupdf_warnings()
    if messages:
        logger.debug("MuPDF messages: %s", messages)
