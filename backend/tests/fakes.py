"""Test doubles for the embedding and reranking interfaces."""

from collections.abc import Sequence

from leaselens.retrieval.embeddings import EmbeddingError, HashingEmbedder
from leaselens.retrieval.rerank import RerankError


class FailingEmbedder(HashingEmbedder):
    """Same model id as ``HashingEmbedder()``, but every call fails (e.g. the model is offline)."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("The embedding model failed to embed the text.")

    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingError("The embedding model failed to embed the text.")


class WordReranker:
    """Scores a text by whether it contains a given word; makes reranking order predictable."""

    def __init__(self, word: str) -> None:
        self._word = word

    @property
    def model_id(self) -> str:
        return "test/word-reranker"

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return [1.0 if self._word in text else 0.0 for text in texts]


class FailingReranker(WordReranker):
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        raise RerankError("The reranking model failed.")
