"""Per-item metrics. Each returns a number per question; aggregation and intervals are in stats."""

import math
from collections.abc import Sequence


def first_relevant_rank(ranked: Sequence[str], gold: set[str]) -> int | None:
    """1-based rank of the first gold clause in a ranked list of clause labels, if any."""
    for rank, label in enumerate(ranked, start=1):
        if label in gold:
            return rank
    return None


def hit_at(ranked: Sequence[str], gold: set[str], k: int) -> float:
    """1 if any gold clause is in the top k (enough to answer, since any gold clause answers)."""
    return float(bool(gold & set(ranked[:k])))


def recall_at(ranked: Sequence[str], gold: set[str], k: int) -> float:
    """Fraction of the gold clauses in the top k."""
    return len(gold & set(ranked[:k])) / len(gold) if gold else 0.0


def reciprocal_rank(ranked: Sequence[str], gold: set[str]) -> float:
    rank = first_relevant_rank(ranked, gold)
    return 1 / rank if rank else 0.0


def ndcg_at(ranked: Sequence[str], gold: set[str], k: int) -> float:
    """Binary-relevance nDCG@k."""
    dcg = sum(1 / math.log2(i + 2) for i, label in enumerate(ranked[:k]) if label in gold)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(gold), k)))
    return dcg / ideal if ideal else 0.0


def dedupe(labels: Sequence[str]) -> list[str]:
    """Clause labels in first-seen order: a clause's later parts don't take extra ranks."""
    return list(dict.fromkeys(labels))
