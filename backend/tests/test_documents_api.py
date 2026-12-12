"""HTTP-level tests for POST /api/v1/documents/extract and the error-response contract."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from leaselens.core.config import Settings
from leaselens.main import create_app
from leaselens.services import document_service
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents/extract"
ClientFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(test_settings: Settings) -> ClientFactory:
    def factory(raise_server_exceptions: bool = True, **overrides: Any) -> TestClient:
        settings = test_settings.model_copy(update=overrides)
        return TestClient(create_app(settings), raise_server_exceptions=raise_server_exceptions)

    return factory


def _upload(
    client: TestClient,
    data: bytes,
    filename: str = "lease.pdf",
    content_type: str = "application/pdf",
) -> Any:
    return client.post(URL, files={"file": (filename, data, content_type)})


def _assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["message"]


def test_extracts_pages_from_valid_pdf(client: TestClient) -> None:
    response = _upload(client, make_pdf(SAMPLE_LEASE_PAGES))

    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "lease.pdf"
    assert body["page_count"] == 3
    assert len(body["sha256"]) == 64
    assert body["warnings"] == []
    assert [p["page_number"] for p in body["pages"]] == [1, 2, 3]
    assert body["pages"][1]["text"] == SAMPLE_LEASE_PAGES[1]
    assert body["total_characters"] == sum(p["char_count"] for p in body["pages"])


def test_reports_scanned_page_warning(client: TestClient) -> None:
    response = _upload(client, make_pdf(["Clause", ""], image_pages={2}))

    assert response.status_code == 200
    (warning,) = response.json()["warnings"]
    assert warning["code"] == "no_text_layer"
    assert warning["pages"] == [2]
    assert "Page(s) 2" in warning["message"]


def test_strips_path_from_client_filename(client: TestClient) -> None:
    response = _upload(client, make_pdf(SAMPLE_LEASE_PAGES), filename="../../etc/My Lease.pdf")

    assert response.json()["filename"] == "My Lease.pdf"


def test_rejects_non_pdf_despite_pdf_name_and_content_type(client: TestClient) -> None:
    _assert_error(_upload(client, b"just some text"), 415, "not_a_pdf")


def test_rejects_empty_file(client: TestClient) -> None:
    _assert_error(_upload(client, b""), 422, "empty_file")


def test_rejects_corrupt_pdf(client: TestClient) -> None:
    _assert_error(_upload(client, b"%PDF-1.7\n" + b"x" * 500), 422, "corrupt_pdf")


def test_rejects_password_protected_pdf(client: TestClient) -> None:
    _assert_error(
        _upload(client, make_pdf(SAMPLE_LEASE_PAGES, user_password="secret")), 422, "encrypted_pdf"
    )


def test_rejects_file_over_size_limit(make_client: ClientFactory) -> None:
    client = make_client(max_upload_size_mb=1)
    _assert_error(_upload(client, b"%PDF-" + b"0" * (1024 * 1024)), 413, "file_too_large")


def test_rejects_pdf_over_page_limit(make_client: ClientFactory) -> None:
    client = make_client(max_pages=2)
    _assert_error(_upload(client, make_pdf(SAMPLE_LEASE_PAGES)), 422, "too_many_pages")


def test_missing_file_field_uses_error_shape(client: TestClient) -> None:
    response = client.post(URL)

    _assert_error(response, 422, "request_validation_error")
    assert response.json()["error"]["details"][0]["loc"] == ["body", "file"]


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    _assert_error(client.get("/api/v1/does-not-exist"), 404, "not_found")


def test_unexpected_error_returns_generic_500(
    make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("internal detail that must not leak")

    monkeypatch.setattr(document_service, "extract_pdf_document", explode)
    client = make_client(raise_server_exceptions=False)

    response = _upload(client, make_pdf(SAMPLE_LEASE_PAGES))

    _assert_error(response, 500, "internal_error")
    assert "internal detail" not in response.text


def test_the_sample_lease_is_added_once(client: TestClient) -> None:
    first = client.post("/api/v1/documents/sample")
    again = client.post("/api/v1/documents/sample")

    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    assert first.json()["filename"] == "Sample lease (FTC).pdf"
    assert first.json()["page_count"] >= 2
