"""Embedding storage, the embeddings endpoint, and semantic/hybrid search, over HTTP.

A deterministic HashingEmbedder stands in for the real model (see test_model_retrieval.py for
the real one), so these tests check plumbing and policies, not retrieval quality.
"""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from fakes import FailingEmbedder, FailingReranker, WordReranker
from leaselens.core.config import Settings
from leaselens.main import create_app
from leaselens.retrieval.embeddings import Embedder, HashingEmbedder
from leaselens.retrieval.rerank import Reranker
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"
MakeClient = Callable[..., TestClient]


@pytest.fixture
def make_client(database: Engine, test_settings: Settings) -> Iterator[MakeClient]:
    """Build a client whose app uses the given embedder and reranker. ``set_models`` on an
    existing client swaps them, e.g. to simulate the model coming back online."""
    clients: list[TestClient] = []

    def make(embedder: Embedder | None = None, reranker: Reranker | None = None) -> TestClient:
        app = create_app(test_settings)
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        set_models(client, embedder, reranker)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def set_models(client: TestClient, embedder: Embedder | None, reranker: Reranker | None) -> None:
    app: Any = client.app
    app.state.embedder = embedder
    app.state.reranker = reranker


def _upload(client: TestClient, pages: tuple[str, ...] | list[str] = SAMPLE_LEASE_PAGES) -> Any:
    response = client.post(URL, files={"file": ("lease.pdf", make_pdf(list(pages)), "a/pdf")})
    assert response.status_code in (200, 201)
    return response.json()


def _search(client: TestClient, document_id: str, **body: Any) -> Any:
    return client.post(f"{URL}/{document_id}/search", json=body)


def _embedding_rows(database: Engine, model: str | None = None) -> int:
    query = "SELECT count(*) FROM chunk_embeddings" + (" WHERE model = :m" if model else "")
    with database.connect() as connection:
        return int(connection.scalar(text(query), {"m": model}) or 0)


# --- Embedding at upload and the embeddings endpoint ------------------------------------------


def test_upload_embeds_every_chunk(make_client: MakeClient, database: Engine) -> None:
    client = make_client(HashingEmbedder())

    document = _upload(client)

    assert document["embedding_status"] == "complete"
    chunks = client.get(f"{URL}/{document['id']}/chunks").json()["items"]
    assert _embedding_rows(database, "test/hashing-64") == len(chunks) == 4
    assert client.get(f"{URL}/{document['id']}").json()["embedding_status"] == "complete"
    assert client.get(URL).json()["items"][0]["embedding_status"] == "complete"


def test_embedding_failure_does_not_fail_the_upload(make_client: MakeClient) -> None:
    client = make_client(FailingEmbedder())

    response = client.post(URL, files={"file": ("l.pdf", make_pdf(list(SAMPLE_LEASE_PAGES)), "")})

    assert response.status_code == 201
    assert response.json()["embedding_status"] == "missing"


def test_embeddings_endpoint_fills_in_missing_embeddings_once(make_client: MakeClient) -> None:
    client = make_client(FailingEmbedder())
    document_id = _upload(client)["id"]

    set_models(client, HashingEmbedder(), None)  # the model is available again
    first = client.post(f"{URL}/{document_id}/embeddings")
    second = client.post(f"{URL}/{document_id}/embeddings")

    assert first.status_code == 200
    assert first.json() == {
        "document_id": document_id,
        "model": "test/hashing-64",
        "embedded_now": 4,
        "embedded_chunks": 4,
        "total_chunks": 4,
        "status": "complete",
    }
    assert second.json()["embedded_now"] == 0  # idempotent


def test_reuploading_fills_in_missing_embeddings(make_client: MakeClient) -> None:
    client = make_client(FailingEmbedder())
    _upload(client)

    set_models(client, HashingEmbedder(), None)

    assert _upload(client)["embedding_status"] == "complete"


def test_a_new_model_needs_its_own_embeddings_and_old_ones_are_kept(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]

    set_models(client, HashingEmbedder(dimension=32), None)

    assert client.get(f"{URL}/{document_id}").json()["embedding_status"] == "missing"
    assert client.post(f"{URL}/{document_id}/embeddings").json()["embedded_now"] == 4
    assert _embedding_rows(database) == 8  # both models' vectors, side by side


def test_deleting_a_document_deletes_its_embeddings(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]

    assert client.delete(f"{URL}/{document_id}").status_code == 204
    assert _embedding_rows(database) == 0


def test_embeddings_switched_off(make_client: MakeClient) -> None:
    client = make_client(embedder=None)
    document = _upload(client)

    response = client.post(f"{URL}/{document['id']}/embeddings")

    assert document["embedding_status"] == "disabled"
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "embeddings_unavailable"


def test_embeddings_for_unknown_document_is_404(make_client: MakeClient) -> None:
    client = make_client(HashingEmbedder())

    response = client.post(f"{URL}/00000000-0000-0000-0000-000000000000/embeddings")

    assert response.status_code == 404


# --- Semantic and hybrid search ----------------------------------------------------------------


def test_semantic_search_ranks_every_chunk_by_similarity(make_client: MakeClient) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]

    body = _search(client, document_id, query="security deposit", mode="semantic", top_k=4).json()

    assert body["retrievers"] == ["semantic"]
    assert body["score_kind"] == "cosine"
    assert body["embedding_model"] == "test/hashing-64"
    results = body["results"]
    assert len(results) == 4  # no relevance cut-off: every embedded chunk is ranked
    assert results[0]["chunk"]["section_title"] == "Security Deposit"
    assert [r["semantic_rank"] for r in results] == [1, 2, 3, 4]
    similarities = [r["semantic_similarity"] for r in results]
    assert similarities == sorted(similarities, reverse=True)
    assert all(r["score"] == r["semantic_similarity"] for r in results)


def test_hybrid_search_fuses_both_rankings(make_client: MakeClient) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]

    body = _search(client, document_id, query="security deposit").json()  # hybrid by default

    assert body["mode"] == "hybrid"
    assert body["retrievers"] == ["keyword", "semantic"]
    assert body["score_kind"] == "rrf"
    assert body["notices"] == []
    top = body["results"][0]
    assert top["chunk"]["section_title"] == "Security Deposit"
    assert (top["keyword_rank"], top["semantic_rank"]) == (1, 1)
    assert top["score"] == pytest.approx(2 / 61)


def test_hybrid_falls_back_to_keyword_when_the_document_is_not_embedded(
    make_client: MakeClient,
) -> None:
    client = make_client(FailingEmbedder())
    document_id = _upload(client)["id"]
    set_models(client, HashingEmbedder(), None)  # model available, but no stored embeddings

    body = _search(client, document_id, query="deposit").json()

    assert body["retrievers"] == ["keyword"]
    assert "no embeddings" in body["notices"][0]
    assert body["results"][0]["chunk"]["section_title"] == "Security Deposit"


def test_hybrid_falls_back_to_keyword_when_the_query_cannot_be_embedded(
    make_client: MakeClient,
) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]
    set_models(client, FailingEmbedder(), None)  # same model id, but now failing

    body = _search(client, document_id, query="deposit").json()

    assert body["retrievers"] == ["keyword"]
    assert "failed to embed" in body["notices"][0]


@pytest.mark.parametrize("embedder", [None, FailingEmbedder()])
def test_semantic_mode_fails_loudly_when_unavailable(
    make_client: MakeClient, embedder: Embedder | None
) -> None:
    client = make_client(embedder)
    document_id = _upload(client)["id"]

    response = _search(client, document_id, query="deposit", mode="semantic")

    assert response.status_code == 503
    assert response.json()["error"]["code"] in {"embeddings_unavailable", "embedding_failed"}


def test_partially_embedded_document_is_searched_with_a_notice(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(HashingEmbedder())
    document_id = _upload(client)["id"]
    with database.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM chunk_embeddings WHERE chunk_id = "
                "(SELECT id FROM chunks WHERE document_id = :d AND chunk_index = 0)"
            ),
            {"d": document_id},
        )

    body = _search(client, document_id, query="rent").json()

    assert body["retrievers"] == ["keyword", "semantic"]
    assert "Only 3 of 4 chunks are embedded" in body["notices"][0]
    assert client.get(f"{URL}/{document_id}").json()["embedding_status"] == "partial"


# --- Reranking ---------------------------------------------------------------------------------


def test_reranker_reorders_candidates(make_client: MakeClient) -> None:
    client = make_client(HashingEmbedder(), WordReranker("Rent"))
    document_id = _upload(client)["id"]

    body = _search(client, document_id, query="security deposit").json()

    assert body["score_kind"] == "rerank"
    assert body["reranker_model"] == "test/word-reranker"
    assert body["results"][0]["chunk"]["section_title"] == "Rent"
    assert body["results"][0]["score"] == 1.0


def test_reranker_failure_keeps_first_stage_order_with_a_notice(make_client: MakeClient) -> None:
    client = make_client(HashingEmbedder(), FailingReranker("x"))
    document_id = _upload(client)["id"]

    body = _search(client, document_id, query="security deposit").json()

    assert body["score_kind"] == "rrf"
    assert body["reranker_model"] is None
    assert "Reranking unavailable" in body["notices"][0]
    assert body["results"][0]["chunk"]["section_title"] == "Security Deposit"
