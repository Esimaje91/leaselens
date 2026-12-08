"""Helpers for handling uploaded files safely."""

from pathlib import PurePosixPath

from fastapi import UploadFile

from leaselens.ingestion.errors import FileTooLargeError

READ_CHUNK_BYTES = 1024 * 1024
DEFAULT_FILENAME = "upload.pdf"
MAX_FILENAME_LENGTH = 255


def read_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an upload into memory, stopping as soon as it exceeds ``max_bytes``.

    Starlette has already spooled the request body to a temporary file (on disk above 1 MB), so this
    caps *our* memory use. Capping the total request size the server accepts is a reverse-proxy
    concern (Phase 7).
    """
    buffer = bytearray()
    while chunk := upload.file.read(READ_CHUNK_BYTES):
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise FileTooLargeError.for_limit(max_bytes)
    return bytes(buffer)


def safe_display_name(filename: str | None) -> str:
    """Reduce a client-supplied filename to a bare name for display only. Never use it as a path."""
    name = PurePosixPath((filename or "").replace("\\", "/")).name.strip()
    return name[:MAX_FILENAME_LENGTH] or DEFAULT_FILENAME
