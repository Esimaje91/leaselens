"""Tests for local file storage."""

import hashlib
from pathlib import Path

import pytest

from leaselens.storage.file_store import InvalidStorageKeyError, LocalFileStore, pdf_key_for

KEY = pdf_key_for(hashlib.sha256(b"lease").hexdigest())


@pytest.fixture
def store(tmp_path: Path) -> LocalFileStore:
    return LocalFileStore(tmp_path / "uploads")  # directory doesn't exist yet


def test_save_read_exists_delete_roundtrip(store: LocalFileStore) -> None:
    assert not store.exists(KEY)

    store.save(KEY, b"%PDF-1.7 content")

    assert store.exists(KEY)
    assert store.read(KEY) == b"%PDF-1.7 content"
    store.delete(KEY)
    assert not store.exists(KEY)


def test_save_is_idempotent_and_leaves_no_temp_files(store: LocalFileStore, tmp_path: Path) -> None:
    store.save(KEY, b"same bytes")
    store.save(KEY, b"same bytes")

    assert sorted(p.name for p in (tmp_path / "uploads").iterdir()) == [KEY]


def test_delete_missing_file_is_not_an_error(store: LocalFileStore) -> None:
    store.delete(KEY)


@pytest.mark.parametrize(
    "key",
    [
        "../../etc/passwd",
        "../" + KEY,
        "/" + KEY,
        KEY.replace(".pdf", ".exe"),
        KEY.upper(),
        "short.pdf",
        "",
    ],
)
def test_rejects_keys_it_did_not_generate(store: LocalFileStore, key: str) -> None:
    with pytest.raises(InvalidStorageKeyError):
        store.save(key, b"x")
