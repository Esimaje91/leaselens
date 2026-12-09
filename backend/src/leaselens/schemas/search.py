"""API schemas for searching within a document."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from leaselens.schemas.documents import ChunkResponse
from leaselens.services.search_service import SearchMode

MAX_QUERY_CHARS = 1000
MAX_TOP_K = 50


class SearchRequest(BaseModel):
    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS)
    ] = Field(description="A question or keywords, e.g. 'Can the landlord keep my deposit?'")
    top_k: int = Field(default=5, ge=1, le=MAX_TOP_K, description="Maximum number of results.")
    mode: SearchMode = Field(
        default=SearchMode.HYBRID,
        description="'keyword': BM25 over stemmed words (exact vocabulary). 'semantic': "
        "embedding similarity (meaning). 'hybrid': both, fused by rank; falls back to keyword "
        "with a notice when semantic search is unavailable.",
    )


class SearchHitResponse(BaseModel):
    rank: int = Field(ge=1)
    score: float = Field(
        description="Score of the final ordering (see score_kind); comparable within one response."
    )
    keyword_rank: int | None = Field(
        description="Position in the keyword ranking; null if keyword search did not find it."
    )
    semantic_rank: int | None = Field(
        description="Position in the semantic ranking; null if semantic search did not run or "
        "did not rank it among its candidates."
    )
    semantic_similarity: float | None = Field(
        description="Cosine similarity between the query and the chunk embeddings."
    )
    matched_terms: list[str] = Field(
        description="Query terms (stemmed) that occur in this chunk, e.g. 'deposit', 'clean'."
    )
    chunk: ChunkResponse


class SearchResponse(BaseModel):
    document_id: uuid.UUID
    mode: SearchMode = Field(description="The mode requested.")
    retrievers: list[Literal["keyword", "semantic"]] = Field(
        description="What actually ran. Hybrid lists only 'keyword' if it fell back."
    )
    score_kind: Literal["bm25", "cosine", "rrf", "rerank"]
    query_terms: list[str] = Field(
        description="The query as keyword search understood it: stemmed words, without "
        "stopwords such as 'the'. Empty if the query had no searchable words."
    )
    notices: list[str] = Field(
        description="Anything that limited this search, e.g. a fallback to keyword-only."
    )
    embedding_model: str | None
    reranker_model: str | None = Field(description="Set when results were reranked.")
    results: list[SearchHitResponse] = Field(
        description="Most relevant first. Keyword mode returns only chunks sharing a term with "
        "the query, so it may return fewer than top_k, or none."
    )
