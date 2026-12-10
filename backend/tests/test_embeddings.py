"""Unit tests for embedders, rerankers and their construction (no database, no real models)."""

import math
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from leaselens.core.config import EmbeddingProvider, RerankerProvider, Settings
from leaselens.db.models import Chunk
from leaselens.retrieval.embeddings import (
    EmbeddingError,
    FastEmbedEmbedder,
    HashingEmbedder,
)
from leaselens.retrieval.providers import build_embedder, build_reranker
from leaselens.retrieval.rerank import FastEmbedReranker, RerankError
from leaselens.services.embedding_service import embedding_text

BGE = "BAAI/bge-small-en-v1.5"


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / math.hypot(*a) / math.hypot(*b)


# --- HashingEmbedder (the test double used elsewhere) -----------------------------------------


def test_hashing_embedder_is_deterministic_normalised_and_word_sensitive() -> None:
    embedder = HashingEmbedder()
    deposit, deposit_again, pets = embedder.embed_documents(
        ["security deposit refund", "security deposit refund", "no pets allowed"]
    )

    assert deposit == deposit_again
    assert math.hypot(*deposit) == pytest.approx(1.0)
    query = embedder.embed_query("deposit")
    assert _cosine(query, deposit) > _cosine(query, pets)
    assert math.hypot(*embedder.embed_query("")) == pytest.approx(1.0)  # never the zero vector


# --- FastEmbedEmbedder, with a stub in place of the ONNX model -------------------------------


class StubModel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], dict[str, Any]]] = []

    def passage_embed(self, texts: Iterable[str], **kwargs: Any) -> Iterable[Any]:
        texts = list(texts)
        self.calls.append(("passage", texts, kwargs))
        return ([float(len(t)), 1.0] for t in texts)

    def query_embed(self, query: str | Iterable[str], **kwargs: Any) -> Iterable[Any]:
        queries = [query] if isinstance(query, str) else list(query)
        self.calls.append(("query", queries, kwargs))
        return ([float(len(q)), 2.0] for q in queries)


def _embedder(model: str = BGE) -> tuple[FastEmbedEmbedder, StubModel, list[int]]:
    stub, loads = StubModel(), []

    def loader() -> StubModel:
        loads.append(1)
        return stub

    return FastEmbedEmbedder(model, cache_dir=Path("unused"), loader=loader), stub, loads


def test_model_loads_lazily_and_only_once() -> None:
    embedder, _, loads = _embedder()
    assert loads == []  # constructing the embedder loads nothing

    embedder.embed_documents(["a"])
    embedder.embed_query("b")

    assert loads == [1]
    assert embedder.embed_documents([]) == []


def test_documents_use_passage_embedding_and_queries_get_the_bge_instruction() -> None:
    embedder, stub, _ = _embedder()

    assert embedder.embed_documents(["abc", "de"]) == [[3.0, 1.0], [2.0, 1.0]]
    embedder.embed_query("Can I have a dog?")

    assert stub.calls[0][0] == "passage"
    assert stub.calls[1] == (
        "query",
        ["Represent this sentence for searching relevant passages: Can I have a dog?"],
        {},
    )


def test_models_without_a_known_instruction_get_the_raw_query() -> None:
    embedder, stub, _ = _embedder("sentence-transformers/all-MiniLM-L6-v2")

    embedder.embed_query("dog")

    assert stub.calls[0][1] == ["dog"]


def test_load_failure_raises_embedding_error() -> None:
    def loader() -> StubModel:
        raise OSError("network unreachable")

    embedder = FastEmbedEmbedder(BGE, cache_dir=Path("unused"), loader=loader)

    with pytest.raises(EmbeddingError, match="internet connection") as excinfo:
        embedder.embed_query("rent")
    assert isinstance(excinfo.value.__cause__, OSError)  # the cause is kept, not swallowed


def test_inference_failure_and_wrong_count_raise_embedding_error() -> None:
    class Broken(StubModel):
        def passage_embed(self, texts: Iterable[str], **kwargs: Any) -> Iterable[Any]:
            raise RuntimeError("onnx failure")

    class Short(StubModel):
        def passage_embed(self, texts: Iterable[str], **kwargs: Any) -> Iterable[Any]:
            return [[1.0]]

    with pytest.raises(EmbeddingError, match="failed to embed"):
        FastEmbedEmbedder(BGE, cache_dir=Path("u"), loader=Broken).embed_documents(["a"])
    with pytest.raises(EmbeddingError, match="Expected 2 embeddings"):
        FastEmbedEmbedder(BGE, cache_dir=Path("u"), loader=Short).embed_documents(["a", "b"])


# --- FastEmbedReranker -------------------------------------------------------------------------


class StubCrossEncoder:
    def rerank(self, query: str, documents: Iterable[str], **kwargs: Any) -> Iterable[float]:
        return [float(query in d) for d in documents]


def test_reranker_scores_in_order_and_wraps_failures() -> None:
    reranker = FastEmbedReranker("m", cache_dir=Path("u"), loader=StubCrossEncoder)

    assert reranker.score("pet", ["no pets", "rent"]) == [1.0, 0.0]
    assert reranker.score("pet", []) == []

    class Broken(StubCrossEncoder):
        def rerank(self, query: str, documents: Iterable[str], **kwargs: Any) -> Iterable[float]:
            raise RuntimeError("boom")

    with pytest.raises(RerankError):
        FastEmbedReranker("m", cache_dir=Path("u"), loader=Broken).score("q", ["a"])


# --- Construction from settings and the embedded text ------------------------------------------


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, database_url=SecretStr("postgresql://x"), **overrides)


def test_providers_follow_settings() -> None:
    assert build_embedder(_settings(embedding_provider=EmbeddingProvider.NONE)) is None
    assert build_reranker(_settings(reranker=RerankerProvider.NONE)) is None
    assert isinstance(build_reranker(_settings()), FastEmbedReranker)  # on by default

    embedder = build_embedder(_settings())  # local is the default
    reranker = build_reranker(_settings(reranker=RerankerProvider.LOCAL))
    assert isinstance(embedder, FastEmbedEmbedder)
    assert embedder.model_id == BGE
    assert isinstance(reranker, FastEmbedReranker)


@pytest.mark.parametrize(
    ("number", "title", "expected"),
    [
        ("7", "Security Deposit", "Section 7: Security Deposit\n\nbody"),
        ("7", None, "Section 7\n\nbody"),
        (None, None, "body"),
    ],
)
def test_embedding_text_prefixes_clause_context(
    number: str | None, title: str | None, expected: str
) -> None:
    chunk = Chunk(id=uuid.uuid4(), section_number=number, section_title=title, text="body")

    assert embedding_text(chunk) == expected
