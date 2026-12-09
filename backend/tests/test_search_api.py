"""Search within a stored document: service and HTTP behaviour on small generated leases."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"


def _upload(client: TestClient, data: bytes) -> str:
    response = client.post(URL, files={"file": ("lease.pdf", data, "application/pdf")})
    assert response.status_code == 201
    document_id: str = response.json()["id"]
    return document_id


def _search(client: TestClient, document_id: str, **body: Any) -> Any:
    return client.post(f"{URL}/{document_id}/search", json=body)


def test_search_returns_the_relevant_clause_with_provenance(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    response = _search(db_client, document_id, query="How much is the security deposit?")

    assert response.status_code == 200
    body = response.json()
    # The default mode is hybrid; with embeddings switched off it falls back to keyword, visibly.
    assert body["mode"] == "hybrid"
    assert body["retrievers"] == ["keyword"]
    assert body["score_kind"] == "bm25"
    assert "switched off" in body["notices"][0]
    assert body["query_terms"] == ["deposit", "much", "secur"]  # stemmed, stopwords removed
    top = body["results"][0]
    assert top["rank"] == 1
    assert top["keyword_rank"] == 1
    assert top["matched_terms"] == ["deposit", "secur"]
    assert top["chunk"]["section_number"] == "3"
    assert top["chunk"]["section_title"] == "Security Deposit"
    assert top["chunk"]["page_start"] == 3


def test_stemming_matches_other_word_forms(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    results = _search(db_client, document_id, query="paying").json()["results"]

    assert {r["chunk"]["section_number"] for r in results} == {"2", "3"}  # "pay" in both


def test_results_are_limited_to_matching_chunks_and_top_k(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    assert len(_search(db_client, document_id, query="tenant", top_k=2).json()["results"]) == 2
    assert _search(db_client, document_id, query="swimming pool").json()["results"] == []


def test_stopword_only_query_returns_no_results(db_client: TestClient) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    body = _search(db_client, document_id, query="the and of").json()

    assert body["query_terms"] == []
    assert body["results"] == []


def test_search_is_scoped_to_one_document(db_client: TestClient) -> None:
    lease = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))
    other = _upload(db_client, make_pdf(["1. Pets. Tenant may keep one cat."]))

    assert _search(db_client, lease, query="cat").json()["results"] == []
    hits = _search(db_client, other, query="cat").json()["results"]
    assert [h["chunk"]["section_title"] for h in hits] == ["Pets"]


def test_unknown_document_is_404(db_client: TestClient) -> None:
    response = _search(db_client, str(uuid.uuid4()), query="rent")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "document_not_found"


@pytest.mark.parametrize(
    "body",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "rent", "top_k": 0},
        {"query": "rent", "top_k": 51},
        {"query": "rent", "mode": "vector"},
    ],
)
def test_invalid_requests_are_422(db_client: TestClient, body: dict[str, Any]) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    response = _search(db_client, document_id, **body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request_validation_error"


def test_search_vector_is_generated_by_the_database(
    db_client: TestClient, database: Engine
) -> None:
    document_id = _upload(db_client, make_pdf(SAMPLE_LEASE_PAGES))

    with database.connect() as connection:
        vector = connection.scalar(
            text(
                "SELECT search_vector::text FROM chunks "
                "WHERE document_id = :id AND section_number = '3'"
            ),
            {"id": document_id},
        )

    # Title words carry weight A as well as their body occurrence (weight D, shown unlabelled).
    assert "'deposit':2A,5,10" in vector
