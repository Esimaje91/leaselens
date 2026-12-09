"""Reciprocal Rank Fusion (Cormack, Clarke & Büttcher, SIGIR 2009).

Combines several rankings of the same items into one::

    score(item) = sum over rankings containing the item of  1 / (k + rank)

with ranks starting at 1. It uses ranks only, never raw scores, which is the point: BM25 scores
and cosine similarities live on unrelated scales, and averaging them needs fragile calibration.
``k`` dampens the advantage of the very top ranks; 60 is the value from the paper and the common
default.
"""

from collections.abc import Hashable, Sequence
from typing import TypeVar

DEFAULT_RRF_K = 60

K = TypeVar("K", bound=Hashable)


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[K]], *, k: int = DEFAULT_RRF_K
) -> list[tuple[K, float]]:
    """Fuse rankings (each best first) into ``(item, score)`` pairs, best first.

    An item missing from a ranking simply gets nothing from it. Ties are broken by the order in
    which items are first seen, scanning the rankings in order, so the result is deterministic.

    Raises:
        ValueError: ``k`` is negative, or an item appears twice in one ranking.
    """
    if k < 0:
        raise ValueError("k must be >= 0")

    scores: dict[K, float] = {}
    for ranking in rankings:
        if len(set(ranking)) != len(ranking):
            raise ValueError("an item appears more than once in a ranking")
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)

    return sorted(scores.items(), key=lambda pair: -pair[1])  # stable: ties keep first-seen order
