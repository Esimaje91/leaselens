"""Text embeddings: the interface, a local fastembed implementation, and a deterministic fake.

An embedder turns text into a vector such that texts with similar meaning have a high cosine
similarity. Retrieval code depends only on the ``Embedder`` protocol, so the model or provider can
change (another local model, or a hosted API) without touching the search logic.
"""

import hashlib
import logging
import math
import re
import threading
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol

from leaselens.core.exceptions import LeaseLensError

logger = logging.getLogger(__name__)

# Many retrieval models are trained with an instruction in front of *queries* (not documents).
# fastembed's query_embed() does not add it for these models, so we do. Source: the BGE v1.5
# model cards ("Represent this sentence for searching relevant passages: ").
_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
QUERY_PREFIXES: dict[str, str] = {
    "BAAI/bge-small-en-v1.5": _BGE_QUERY_PREFIX,
    "BAAI/bge-base-en-v1.5": _BGE_QUERY_PREFIX,
    "BAAI/bge-large-en-v1.5": _BGE_QUERY_PREFIX,
}


class EmbeddingError(LeaseLensError):
    """The embedding model could not be loaded or failed to embed."""

    status_code = 503
    code = "embedding_failed"


class Embedder(Protocol):
    @property
    def model_id(self) -> str:
        """Identifies the model; stored with every vector, since vectors from different models
        are not comparable."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        ...

    def embed_query(self, text: str) -> list[float]: ...


class _TextEmbeddingModel(Protocol):
    """The part of ``fastembed.TextEmbedding`` we use (lets tests substitute a stub)."""

    def passage_embed(self, texts: Iterable[str], **kwargs: Any) -> Iterable[Any]: ...

    def query_embed(self, query: str | Iterable[str], **kwargs: Any) -> Iterable[Any]: ...


class FastEmbedEmbedder:
    """Runs an ONNX embedding model on the CPU via fastembed.

    The model is loaded on first use (downloading it once into ``cache_dir``), so the app starts
    quickly and works offline until semantic search is actually needed. Loading is guarded by a
    lock because FastAPI runs sync handlers on several threads; inference itself is thread-safe.
    """

    def __init__(
        self,
        model_name: str,
        *,
        cache_dir: Path,
        batch_size: int = 32,
        loader: Callable[[], _TextEmbeddingModel] | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._query_prefix = QUERY_PREFIXES.get(model_name, "")
        self._loader = loader or self._load_fastembed
        self._model: _TextEmbeddingModel | None = None
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return self._model_name

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._run(lambda m: m.passage_embed(list(texts), batch_size=self._batch_size))
        if len(vectors) != len(texts):
            raise EmbeddingError(f"Expected {len(texts)} embeddings, got {len(vectors)}.")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        [vector] = self._run(lambda m: m.query_embed([self._query_prefix + text]))
        return vector

    def _run(self, call: Callable[[_TextEmbeddingModel], Iterable[Any]]) -> list[list[float]]:
        model = self._get_model()
        try:
            return [[float(x) for x in vector] for vector in call(model)]
        except Exception as exc:
            logger.exception("Embedding with %s failed", self._model_name)
            raise EmbeddingError("The embedding model failed to embed the text.") from exc

    def _get_model(self) -> _TextEmbeddingModel:
        with self._lock:
            if self._model is None:
                logger.info("Loading embedding model %s", self._model_name)
                try:
                    self._model = self._loader()
                except Exception as exc:
                    logger.exception("Could not load embedding model %s", self._model_name)
                    raise EmbeddingError(
                        f"Could not load the embedding model {self._model_name!r}. On first use "
                        "it is downloaded, which needs an internet connection."
                    ) from exc
            return self._model

    def _load_fastembed(self) -> _TextEmbeddingModel:
        from fastembed import TextEmbedding  # imported lazily: loading onnxruntime takes time

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        return TextEmbedding(self._model_name, cache_dir=str(self._cache_dir))


class HashingEmbedder:
    """A deterministic, offline stand-in for tests: a bag of words hashed into a fixed number of
    dimensions, L2-normalised. Texts sharing words are similar; it knows no synonyms."""

    def __init__(self, dimension: int = 64) -> None:
        self._dimension = dimension

    @property
    def model_id(self) -> str:
        return f"test/hashing-{self._dimension}"

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        vector[0] = 0.01  # never the zero vector, whose cosine distance is undefined
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vector[1 + int.from_bytes(digest) % (self._dimension - 1)] += 1.0
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector]
