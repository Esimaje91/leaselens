"""Keyword ranking with BM25 over one document's chunks.

Why BM25 rather than PostgreSQL's ``ts_rank``: ``ts_rank`` has no inverse document frequency, so in
a lease where "landlord" appears in nearly every clause it counts as much as "deposit". BM25 weights
each term by how rare it is *in this lease* and saturates repeated occurrences.

The input is already normalised terms (lexemes) per chunk, as produced by PostgreSQL's text-search
parser; this module only does arithmetic, so it is deterministic and unit-testable.

Scoring (the common Lucene/Robertson variant, with a non-negative IDF)::

    idf(t)      = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
    tf(t, c)    = body_count(t, c) + title_weight * title_count(t, c)
    norm(c)     = 1 - b + b * len(c) / avglen
    score(c, q) = sum over t in q of  idf(t) * tf * (k1 + 1) / (tf + k1 * norm(c))

``N`` and ``df`` are counted over the chunks of this document only. ``len(c)`` is the chunk's
number of body terms (stopwords excluded). Title terms add a BM25F-style field weight: a clause
*titled* "Pets" is more likely about pets than one that mentions pets once.
"""

import math
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Generic, TypeVar

TITLE_WEIGHT_LABEL = "A"

K = TypeVar("K", bound=Hashable)  # chunk key, e.g. a chunk id


@dataclass(frozen=True, slots=True)
class BM25Params:
    k1: float = 1.2  # term-frequency saturation: higher = repeated terms keep adding score
    b: float = 0.75  # length normalisation: 0 = none, 1 = full
    title_weight: float = 2.0  # extra weight of a term occurrence in the clause title

    def __post_init__(self) -> None:
        if self.k1 < 0:
            raise ValueError("k1 must be >= 0")
        if not 0 <= self.b <= 1:
            raise ValueError("b must be between 0 and 1")
        if self.title_weight < 0:
            raise ValueError("title_weight must be >= 0")


@dataclass(frozen=True, slots=True)
class TermCounts:
    """How often each term occurs in one chunk's body and title."""

    body: Mapping[str, int] = field(default_factory=dict)
    title: Mapping[str, int] = field(default_factory=dict)

    @property
    def length(self) -> int:
        return sum(self.body.values())

    def __contains__(self, term: object) -> bool:
        return term in self.body or term in self.title


@dataclass(frozen=True, slots=True)
class KeywordHit(Generic[K]):
    key: K
    score: float
    matched_terms: tuple[str, ...]  # query terms found in the chunk, in query order


def term_counts_from_weights(
    occurrences: Iterable[tuple[K, str, Iterable[str]]],
) -> dict[K, TermCounts]:
    """Build per-chunk term counts from ``(chunk key, lexeme, weight label per occurrence)``.

    Occurrences weighted 'A' are in the title; all others are body text.
    """
    body: dict[K, Counter[str]] = {}
    title: dict[K, Counter[str]] = {}
    for key, lexeme, weights in occurrences:
        for weight in weights:
            target = title if weight == TITLE_WEIGHT_LABEL else body
            target.setdefault(key, Counter())[lexeme] += 1
    keys = dict.fromkeys([*body, *title])
    return {k: TermCounts(body=body.get(k, Counter()), title=title.get(k, Counter())) for k in keys}


def bm25_rank(
    query_terms: Iterable[str],
    corpus: Mapping[K, TermCounts],
    params: BM25Params | None = None,
) -> list[KeywordHit[K]]:
    """Rank the chunks in ``corpus`` that contain at least one query term, best first.

    ``corpus`` must contain *every* chunk of the document, including ones without terms, because
    IDF and average length are computed over it. Ties keep the corpus order (reading order).
    """
    params = params or BM25Params()
    terms = list(dict.fromkeys(query_terms))  # de-duplicate, keep order
    n = len(corpus)
    if not terms or n == 0:
        return []

    average_length = sum(c.length for c in corpus.values()) / n
    idf = {}
    for term in terms:
        df = sum(1 for counts in corpus.values() if term in counts)
        idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))

    hits = []
    for key, counts in corpus.items():
        matched = tuple(t for t in terms if t in counts)
        if not matched:
            continue
        norm = 1 - params.b + (params.b * counts.length / average_length if average_length else 0)
        score = 0.0
        for term in matched:
            tf = counts.body.get(term, 0) + params.title_weight * counts.title.get(term, 0)
            score += idf[term] * tf * (params.k1 + 1) / (tf + params.k1 * norm)
        hits.append(KeywordHit(key=key, score=score, matched_terms=matched))

    hits.sort(key=lambda hit: -hit.score)  # stable: ties stay in corpus order
    return hits
