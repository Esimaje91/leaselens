"""HTTP-level tests for stored documents: /api/v1/documents."""

import uuid
from typing import Any

from fastapi.testclient import TestClient

from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"


def _upload(client: TestClient, data: bytes, filename: str = "lease.pdf") -> Any:
    return client.post(URL, files={"file": (filename, data, "application/pdf")})


def test_upload_creates_document(db_client: TestClient) -> None:
    response = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "lease.pdf"
    assert body["page_count"] == 3
    assert body["warnings"] == []
    assert "pages" not in body  # summary only; text comes from GET /documents/{id}
    assert response.headers["location"] == f"{URL}/{body['id']}"


def test_reupload_returns_existing_with_200(db_client: TestClient) -> None:
    data = make_pdf(SAMPLE_LEASE_PAGES)
    first = _upload(db_client, data)

    second = _upload(db_client, data, filename="copy.pdf")

    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]


def test_get_document_returns_pages(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES)).json()["id"]

    response = db_client.get(f"{URL}/{document_id}")

    assert response.status_code == 200
    pages = response.json()["pages"]
    assert [p["page_number"] for p in pages] == [1, 2, 3]
    assert pages[2]["text"] == SAMPLE_LEASE_PAGES[2]
    assert pages[2]["char_count"] == len(SAMPLE_LEASE_PAGES[2])


def test_list_documents(db_client: TestClient) -> None:
    for n in range(3):
        _upload(db_client, make_pdf([f"Lease {n}"]), filename=f"{n}.pdf")

    response = db_client.get(URL, params={"limit": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 2
    assert [item["filename"] for item in body["items"]] == ["2.pdf", "1.pdf"]


def test_delete_document(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES)).json()["id"]

    assert db_client.delete(f"{URL}/{document_id}").status_code == 204
    assert db_client.get(f"{URL}/{document_id}").status_code == 404


def test_unknown_document_returns_404(db_client: TestClient) -> None:
    response = db_client.get(f"{URL}/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "document_not_found"


def test_malformed_id_returns_422(db_client: TestClient) -> None:
    response = db_client.get(f"{URL}/not-a-uuid")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request_validation_error"


def test_invalid_upload_is_rejected_before_storage(db_client: TestClient) -> None:
    response = _upload(db_client, b"plain text")

    assert response.status_code == 415
    assert db_client.get(URL).json()["total"] == 0


def test_list_rejects_out_of_range_limit(db_client: TestClient) -> None:
    assert db_client.get(URL, params={"limit": 1000}).status_code == 422
