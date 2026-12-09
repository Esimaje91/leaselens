"""Search use-case: find the chunks of one stored document that are relevant to a query.

Modes:
- ``keyword``: BM25 over stemmed words (exact vocabulary; see ADR 0005).
- ``semantic``: cosine similarity between the query's and the chunks' embeddings (meaning).
- ``hybrid``: both rankings fused with Reciprocal Rank Fusion (see ADR 0006).

Each retriever contributes its top ``candidate_pool`` chunks. An optional cross-encoder then
re-scores the candidates. ``hybrid`` falls back to keyword-only, with a notice in the result, when
semantic search can't run; ``semantic`` raises instead, because the caller asked for it explicitly.

Privacy: queries can contain personal details, so they are never logged.
"""

import logging
import time
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from sqlalchemy.orm import Session

from leaselens.db.models import Chunk
from leaselens.db.repositories import ChunkSearchRepository, DocumentRepository, EmbeddingRepository
from leaselens.retrieval.embeddings import Embedder, EmbeddingError
from leaselens.retrieval.fusion import reciprocal_rank_fusion
from leaselens.retrieval.keyword import (
    BM25Params,
    KeywordHit,
    TermCounts,
    bm25_rank,
    term_counts_from_weights,
)
from leaselens.retrieval.rerank import Reranker, RerankError
from leaselens.services.embedding_service import embedding_text
from leaselens.services.errors import DocumentNotFoundError, EmbeddingsUnavailableError

logger = logging.getLogger(__name__)

DEFAULT_CANDIDATE_POOL = 20

Retriever = Literal["keyword", "semantic"]
ScoreKind = Literal["bm25", "cosine", "rrf", "rerank"]


class SearchMode(StrEnum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk: Chunk
    rank: int  # 1-based position in the final result
    score: float  # the final ordering's score; see SearchResult.score_kind
    keyword_rank: int | None  # position in the keyword ranking, if the chunk is in it
    semantic_rank: int | None  # position in the semantic ranking, if semantic search ran
    semantic_similarity: float | None  # cosine similarity to the query, if semantic search ran
    matched_terms: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SearchResult:
    document_id: uuid.UUID
    mode: SearchMode  # as requested
    retrievers: tuple[Retriever, ...]  # what actually ran
    score_kind: ScoreKind  # what SearchHit.score is
    query_terms: tuple[str, ...]  # the query as keyword search understood it
    hits: tuple[SearchHit, ...]
    notices: tuple[str, ...]  # e.g. why results are keyword-only
    embedding_model: str | None
    reranker_model: str | None


@dataclass(frozen=True, slots=True)
class _Semantic:
    ranked: list[tuple[uuid.UUID, float]]  # (chunk id, cosine similarity), best first


class SearchService:
    """One instance per request (it holds the request's session)."""

    def __init__(
        self,
        session: Session,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        bm25: BM25Params | None = None,
        candidate_pool: int = DEFAULT_CANDIDATE_POOL,
    ) -> None:
        self._documents = DocumentRepository(session)
        self._search = ChunkSearchRepository(session)
        self._embeddings = EmbeddingRepository(session)
        self._embedder = embedder
        self._reranker = reranker
        self._bm25 = bm25 or BM25Params()
        self._candidate_pool = candidate_pool

    def search(
        self,
        document_id: uuid.UUID,
        query: str,
        *,
        top_k: int,
        mode: SearchMode = SearchMode.KEYWORD,
    ) -> SearchResult:
        """Return up to ``top_k`` chunks of the document, most relevant first.

        Keyword search returns only chunks sharing a term with the query (possibly none).
        Semantic and hybrid search rank every embedded chunk, so they return ``top_k`` results
        whenever the document has that many chunks: there is no relevance cut-off.

        Raises:
            DocumentNotFoundError: no document with this id.
            EmbeddingsUnavailableError, EmbeddingError: ``mode`` is semantic and semantic search
                cannot run.
            ValueError: ``top_k`` < 1.
        """
        if top_k < 1:
            raise ValueError("top_k must be >= 1")
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")

        started = time.perf_counter()
        pool = max(top_k, self._candidate_pool)
        chunks = {c.id: c for c in self._documents.list_chunks(document_id)}
        notices: list[str] = []

        # Keyword search always runs: it is cheap, and its matched terms explain every result.
        query_terms = tuple(self._search.query_lexemes(query))
        keyword = self._keyword(document_id, chunks, query_terms)[:pool]
        keyword_rank = {hit.key: rank for rank, hit in enumerate(keyword, start=1)}
        matched = {hit.key: hit.matched_terms for hit in keyword}

        semantic: _Semantic | None = None
        if mode is not SearchMode.KEYWORD:
            try:
                semantic = self._semantic(document_id, query, pool, notices)
            except (EmbeddingsUnavailableError, EmbeddingError) as exc:
                if mode is SearchMode.SEMANTIC:
                    raise
                logger.warning("Hybrid search on document id=%s fell back to keyword", document_id)
                notices.append(
                    f"Semantic search unavailable: {exc.message} Showing keyword results."
                )

        semantic_rank = (
            {cid: r for r, (cid, _) in enumerate(semantic.ranked, 1)} if semantic else {}
        )
        similarity = dict(semantic.ranked) if semantic else {}

        # The ordering for this mode, as (chunk id, score).
        ordered: list[tuple[uuid.UUID, float]]
        score_kind: ScoreKind
        if mode is SearchMode.SEMANTIC and semantic is not None:
            ordered, score_kind = semantic.ranked, "cosine"
        elif mode is SearchMode.HYBRID and semantic is not None:
            rankings = [[hit.key for hit in keyword], [cid for cid, _ in semantic.ranked]]
            ordered, score_kind = reciprocal_rank_fusion(rankings), "rrf"
        else:
            ordered, score_kind = [(hit.key, hit.score) for hit in keyword], "bm25"
        ordered = ordered[:pool]

        if self._reranker is not None and ordered:
            try:
                ordered = _rerank(self._reranker, query, [chunks[cid] for cid, _ in ordered])
                score_kind = "rerank"
            except RerankError as exc:
                logger.warning("Reranking on document id=%s failed; order kept", document_id)
                notices.append(f"Reranking unavailable: {exc.message} Results are not reranked.")

        hits = tuple(
            SearchHit(
                chunk=chunks[cid],
                rank=rank,
                score=score,
                keyword_rank=keyword_rank.get(cid),
                semantic_rank=semantic_rank.get(cid),
                semantic_similarity=similarity.get(cid),
                matched_terms=matched.get(cid, ()),
            )
            for rank, (cid, score) in enumerate(ordered[:top_k], start=1)
        )
        retrievers: tuple[Retriever, ...]
        if mode is SearchMode.SEMANTIC:
            retrievers = ("semantic",)
        elif semantic is not None:
            retrievers = ("keyword", "semantic")
        else:
            retrievers = ("keyword",)

        logger.info(
            "Searched document id=%s mode=%s retrievers=%s hits=%d in %.0f ms",
            document_id,
            mode,
            "+".join(retrievers),
            len(hits),
            (time.perf_counter() - started) * 1000,
        )
        return SearchResult(
            document_id=document_id,
            mode=mode,
            retrievers=retrievers,
            score_kind=score_kind,
            query_terms=query_terms,
            hits=hits,
            notices=tuple(notices),
            embedding_model=self._embedder.model_id
            if semantic is not None and self._embedder
            else None,
            reranker_model=self._reranker.model_id
            if score_kind == "rerank" and self._reranker
            else None,
        )

    def _keyword(
        self, document_id: uuid.UUID, chunks: dict[uuid.UUID, Chunk], query_terms: tuple[str, ...]
    ) -> list[KeywordHit[uuid.UUID]]:
        if not query_terms:
            return []
        counts = term_counts_from_weights(self._search.term_occurrences(document_id))
        # Every chunk belongs in the corpus, even one without terms: it counts towards N and the
        # average length. Reading order makes ties deterministic.
        corpus = {chunk_id: counts.get(chunk_id, TermCounts()) for chunk_id in chunks}
        return bm25_rank(query_terms, corpus, self._bm25)

    def _semantic(
        self, document_id: uuid.UUID, query: str, pool: int, notices: list[str]
    ) -> _Semantic:
        if self._embedder is None:
            raise EmbeddingsUnavailableError(
                "Embeddings are switched off (LEASELENS_EMBEDDING_PROVIDER=none)."
            )
        model = self._embedder.model_id
        coverage = self._embeddings.coverage([document_id], model).get(document_id)
        if coverage is None:  # no chunks at all
            return _Semantic(ranked=[])
        if coverage.embedded == 0:
            raise EmbeddingsUnavailableError(
                f"This document has no embeddings for {model} yet. "
                f"Create them with POST /documents/{document_id}/embeddings."
            )
        if coverage.embedded < coverage.total:
            notices.append(
                f"Only {coverage.embedded} of {coverage.total} chunks are embedded; semantic "
                f"search ignores the rest until POST /documents/{document_id}/embeddings is run."
            )
        query_vector = self._embedder.embed_query(query)
        return _Semantic(
            ranked=self._embeddings.nearest(document_id, model, query_vector, limit=pool)
        )


def _rerank(
    reranker: Reranker, query: str, candidates: list[Chunk]
) -> list[tuple[uuid.UUID, float]]:
    scores = reranker.score(query, [embedding_text(c) for c in candidates])
    reranked = [(c.id, s) for c, s in zip(candidates, scores, strict=True)]
    return sorted(reranked, key=lambda pair: -pair[1])  # stable: ties keep first-stage order
