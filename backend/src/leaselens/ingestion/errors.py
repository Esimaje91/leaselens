"""Errors raised while validating and extracting uploaded documents."""

from typing import ClassVar

from leaselens.core.exceptions import LeaseLensError


class DocumentError(LeaseLensError):
    """The uploaded document cannot be processed; sending a different file can fix it."""

    status_code: ClassVar[int] = 422
    code: ClassVar[str] = "invalid_document"


class EmptyFileError(DocumentError):
    code = "empty_file"


class FileTooLargeError(DocumentError):
    status_code = 413
    code = "file_too_large"

    @classmethod
    def for_limit(cls, max_bytes: int) -> "FileTooLargeError":
        return cls(f"The file exceeds the {max_bytes / (1024 * 1024):g} MB upload limit.")


class NotAPdfError(DocumentError):
    status_code = 415
    code = "not_a_pdf"


class CorruptPdfError(DocumentError):
    code = "corrupt_pdf"


class EncryptedPdfError(DocumentError):
    code = "encrypted_pdf"


class TooManyPagesError(DocumentError):
    code = "too_many_pages"


class ExtractionError(LeaseLensError):
    """The PDF opened but text extraction failed: a server-side failure, not the client's fault."""

    code = "extraction_failed"
