"""Optional second-stage reranking with a cross-encoder.

An embedding model encodes the query and each chunk *separately*, then compares vectors. A
cross-encoder reads the query and one chunk *together*, so it can judge relevance more precisely,
at the cost of one model run per candidate. It is therefore applied only to the top few
candidates from first-stage retrieval.
"""

import logging
import threading
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol

from leaselens.core.exceptions import LeaseLensError

logger = logging.getLogger(__name__)


class RerankError(LeaseLensError):
    status_code = 503
    code = "rerank_failed"


class Reranker(Protocol):
    @property
    def model_id(self) -> str: ...

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """A relevance score per text, in order. Higher is more relevant."""
        ...


class _CrossEncoderModel(Protocol):
    def rerank(self, query: str, documents: Iterable[str], **kwargs: Any) -> Iterable[float]: ...


class FastEmbedReranker:
    """A local cross-encoder via fastembed, loaded (and downloaded once) on first use."""

    def __init__(
        self,
        model_name: str,
        *,
        cache_dir: Path,
        loader: Callable[[], _CrossEncoderModel] | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._loader = loader or self._load_fastembed
        self._model: _CrossEncoderModel | None = None
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return self._model_name

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        model = self._get_model()
        try:
            scores = [float(s) for s in model.rerank(query, list(texts))]
        except Exception as exc:
            logger.exception("Reranking with %s failed", self._model_name)
            raise RerankError("The reranking model failed.") from exc
        if len(scores) != len(texts):
            raise RerankError(f"Expected {len(texts)} scores, got {len(scores)}.")
        return scores

    def _get_model(self) -> _CrossEncoderModel:
        with self._lock:
            if self._model is None:
                logger.info("Loading reranking model %s", self._model_name)
                try:
                    self._model = self._loader()
                except Exception as exc:
                    logger.exception("Could not load reranking model %s", self._model_name)
                    raise RerankError(
                        f"Could not load the reranking model {self._model_name!r}."
                    ) from exc
            return self._model

    def _load_fastembed(self) -> _CrossEncoderModel:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        return TextCrossEncoder(self._model_name, cache_dir=str(self._cache_dir))
