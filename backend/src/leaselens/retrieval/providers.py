"""Build the configured embedder and reranker from settings."""

from leaselens.core.config import EmbeddingProvider, RerankerProvider, Settings
from leaselens.retrieval.embeddings import Embedder, FastEmbedEmbedder
from leaselens.retrieval.rerank import FastEmbedReranker, Reranker


def build_embedder(settings: Settings) -> Embedder | None:
    """``None`` means embeddings are switched off (keyword search only)."""
    match settings.embedding_provider:
        case EmbeddingProvider.LOCAL:
            return FastEmbedEmbedder(settings.embedding_model, cache_dir=settings.model_cache_dir)
        case EmbeddingProvider.NONE:
            return None


def build_reranker(settings: Settings) -> Reranker | None:
    match settings.reranker:
        case RerankerProvider.LOCAL:
            return FastEmbedReranker(settings.reranker_model, cache_dir=settings.model_cache_dir)
        case RerankerProvider.NONE:
            return None
