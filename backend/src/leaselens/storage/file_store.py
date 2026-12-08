"""Storage for original uploaded files.

``FileStore`` is the interface the services depend on; ``LocalFileStore`` keeps files on disk.
A cloud implementation (e.g. S3) can be added later without touching the services.

Keys are content-addressed (``<sha256>.pdf``), so the same file always maps to the same key and
writes are idempotent.
"""

import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)

# Only keys we generate are accepted: this blocks path traversal like "../../etc/passwd".
_VALID_KEY = re.compile(r"^[0-9a-f]{64}\.pdf$")


class InvalidStorageKeyError(ValueError):
    pass


class FileStore(Protocol):
    def save(self, key: str, data: bytes) -> None: ...
    def read(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...


def pdf_key_for(sha256: str) -> str:
    return f"{sha256}.pdf"


class LocalFileStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def save(self, key: str, data: bytes) -> None:
        """Write atomically: a crash mid-write never leaves a half-written file under ``key``."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".upload-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as tmp_file:
                tmp_file.write(data)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, path)  # atomic rename on the same filesystem
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        if not _VALID_KEY.fullmatch(key):
            raise InvalidStorageKeyError(f"Invalid storage key: {key!r}")
        return self._root / key
