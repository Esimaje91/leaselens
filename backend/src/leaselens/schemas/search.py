"""API schemas for searching within a document."""

import uuid
from typing import Annotated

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
        default=SearchMode.KEYWORD,
        description="Retrieval method. 'keyword' ranks chunks by BM25 over stemmed words.",
    )


class SearchHitResponse(BaseModel):
    rank: int = Field(ge=1)
    score: float = Field(description="Relevance score; comparable only within one response.")
    keyword_rank: int | None = Field(
        description="Position in the keyword ranking; null if keyword search did not find it."
    )
    matched_terms: list[str] = Field(
        description="Query terms (stemmed) that occur in this chunk, e.g. 'deposit', 'clean'."
    )
    chunk: ChunkResponse


class SearchResponse(BaseModel):
    document_id: uuid.UUID
    mode: SearchMode
    query_terms: list[str] = Field(
        description="The query as searched: stemmed words, without stopwords such as 'the'. "
        "Empty if the query had no searchable words."
    )
    results: list[SearchHitResponse] = Field(
        description="Most relevant first. Only chunks sharing a term with the query; "
        "may be fewer than top_k, or empty."
    )
