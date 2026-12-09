"""Search use-case: find the chunks of one stored document that are relevant to a query.

Privacy: queries can contain personal details, so they are never logged; logs carry the document
id, the number of query terms and timings only.
"""

import logging
import time
import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy.orm import Session

from leaselens.db.models import Chunk
from leaselens.db.repositories import ChunkSearchRepository, DocumentRepository
from leaselens.retrieval.keyword import BM25Params, TermCounts, bm25_rank, term_counts_from_weights
from leaselens.services.errors import DocumentNotFoundError

logger = logging.getLogger(__name__)


class SearchMode(StrEnum):
    KEYWORD = "keyword"


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk: Chunk
    rank: int  # 1-based position in the final result
    score: float  # meaningful for comparing hits within one search only
    keyword_rank: int | None  # position in the keyword ranking, if the chunk was in it
    matched_terms: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SearchResult:
    document_id: uuid.UUID
    mode: SearchMode
    query_terms: tuple[str, ...]  # the query as the search engine understood it
    hits: tuple[SearchHit, ...]


class SearchService:
    """One instance per request (it holds the request's session)."""

    def __init__(self, session: Session, *, bm25: BM25Params | None = None) -> None:
        self._documents = DocumentRepository(session)
        self._search = ChunkSearchRepository(session)
        self._bm25 = bm25 or BM25Params()

    def search(
        self,
        document_id: uuid.UUID,
        query: str,
        *,
        top_k: int,
        mode: SearchMode = SearchMode.KEYWORD,
    ) -> SearchResult:
        """Return up to ``top_k`` chunks of the document, most relevant first.

        Only chunks that share at least one term with the query are returned, so the result can
        be shorter than ``top_k``, or empty (for example, a query made only of stopwords).

        Raises:
            DocumentNotFoundError: no document with this id.
            ValueError: ``top_k`` < 1.
        """
        if top_k < 1:
            raise ValueError("top_k must be >= 1")
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")

        started = time.perf_counter()
        query_terms = tuple(self._search.query_lexemes(query))
        hits = self._keyword_hits(document_id, query_terms, top_k) if query_terms else ()

        logger.info(
            "Searched document id=%s mode=%s terms=%d hits=%d in %.0f ms",
            document_id,
            mode,
            len(query_terms),
            len(hits),
            (time.perf_counter() - started) * 1000,
        )
        return SearchResult(document_id=document_id, mode=mode, query_terms=query_terms, hits=hits)

    def _keyword_hits(
        self, document_id: uuid.UUID, query_terms: tuple[str, ...], top_k: int
    ) -> tuple[SearchHit, ...]:
        chunks = {c.id: c for c in self._documents.list_chunks(document_id)}
        counts = term_counts_from_weights(self._search.term_occurrences(document_id))
        # Every chunk belongs in the corpus, even one without terms: it counts towards N and the
        # average length. Reading order makes ties deterministic.
        corpus = {chunk_id: counts.get(chunk_id, TermCounts()) for chunk_id in chunks}

        ranked = bm25_rank(query_terms, corpus, self._bm25)[:top_k]
        return tuple(
            SearchHit(
                chunk=chunks[hit.key],
                rank=rank,
                score=hit.score,
                keyword_rank=rank,
                matched_terms=hit.matched_terms,
            )
            for rank, hit in enumerate(ranked, start=1)
        )
