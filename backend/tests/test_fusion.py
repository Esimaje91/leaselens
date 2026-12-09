"""Unit tests for Reciprocal Rank Fusion."""

import pytest

from leaselens.retrieval.fusion import reciprocal_rank_fusion


def test_scores_match_the_formula() -> None:
    fused = dict(reciprocal_rank_fusion([["a", "b", "c"], ["c", "b"]], k=60))

    assert fused["a"] == pytest.approx(1 / 61)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 62)
    assert fused["c"] == pytest.approx(1 / 63 + 1 / 61)


def test_items_found_by_both_rankers_rise() -> None:
    # 'c' is only third and first; 'b' is second in both; 'a' is first in one list only.
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["c", "b"]])

    assert [item for item, _ in fused] == ["c", "b", "a"]


def test_ties_keep_first_seen_order() -> None:
    fused = reciprocal_rank_fusion([["a", "b"], ["b", "a"]])

    assert [item for item, _ in fused] == ["a", "b"]
    assert fused[0][1] == pytest.approx(fused[1][1])


def test_k_zero_is_plain_reciprocal_rank() -> None:
    assert reciprocal_rank_fusion([["a", "b"]], k=0) == [("a", 1.0), ("b", 0.5)]


def test_single_ranking_keeps_its_order_and_empty_input_gives_nothing() -> None:
    assert [i for i, _ in reciprocal_rank_fusion([["x", "y", "z"]])] == ["x", "y", "z"]
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_invalid_input_is_rejected() -> None:
    with pytest.raises(ValueError, match="k must be"):
        reciprocal_rank_fusion([["a"]], k=-1)
    with pytest.raises(ValueError, match="more than once"):
        reciprocal_rank_fusion([["a", "a"]])
