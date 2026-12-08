"""Document use-cases: orchestration between validation and extraction.

The service knows nothing about HTTP; it takes bytes and returns domain objects, so it can be reused
from a CLI, a background worker, or the evaluation harness.

Privacy: leases contain personal information. Logs identify documents by a short SHA-256 prefix,
never by filename or text content.
"""

import hashlib
import logging
import time

from leaselens.ingestion.models import ExtractedDocument
from leaselens.ingestion.pdf_extractor import detect_warnings, extract_pages
from leaselens.ingestion.validation import UploadLimits, check_file_bytes, open_pdf

logger = logging.getLogger(__name__)


def extract_pdf_document(data: bytes, *, filename: str, limits: UploadLimits) -> ExtractedDocument:
    """Validate ``data`` as a PDF and extract its text page by page.

    Raises:
        DocumentError (subclasses): the file is not a processable PDF.
        ExtractionError: the PDF opened but extraction failed.
    """
    started = time.perf_counter()
    check_file_bytes(data, limits)
    sha256 = hashlib.sha256(data).hexdigest()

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
