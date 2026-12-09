"""Unit tests for BM25 keyword ranking (pure arithmetic, no database)."""

import math

import pytest

from leaselens.retrieval.keyword import (
    BM25Params,
    TermCounts,
    bm25_rank,
    term_counts_from_weights,
)


def _body(**counts: int) -> TermCounts:
    return TermCounts(body=counts)


def _keys(hits: list) -> list:  # type: ignore[type-arg]
    return [h.key for h in hits]


def test_single_term_score_matches_the_formula() -> None:
    # With b=0 and tf=1, the tf factor is (k1+1)/(1+k1) = 1, so the score is exactly the IDF.
    corpus = {"a": _body(deposit=1), "b": _body(rent=1), "c": _body(rent=1)}

    [hit] = bm25_rank(["deposit"], corpus, BM25Params(b=0))

    assert hit.score == pytest.approx(math.log(1 + (3 - 1 + 0.5) / (1 + 0.5)))


def test_rare_terms_outweigh_common_ones() -> None:
    corpus = {
        "landlord-only-1": _body(landlord=1),
        "deposit": _body(landlord=1, deposit=1),
        "landlord-only-2": _body(landlord=1),
    }

    hits = bm25_rank(["landlord", "deposit"], corpus)

    assert hits[0].key == "deposit"
    # 'landlord' is in every chunk, so it contributes little; 'deposit' dominates.
    assert hits[0].score > 3 * hits[1].score


def test_repeated_terms_saturate() -> None:
    params = BM25Params(b=0)
    filler = {f"other{n}": _body(rent=1) for n in range(5)}
    scores = [
        bm25_rank(["pet"], {"x": _body(pet=tf), **filler}, params)[0].score for tf in (1, 2, 3, 100)
    ]
    idf = math.log(1 + (6 - 1 + 0.5) / 1.5)

    assert scores[0] < scores[1] < scores[2] < scores[3] < idf * (params.k1 + 1)  # bounded
    assert scores[2] - scores[1] < scores[1] - scores[0]  # each extra occurrence adds less


def test_longer_chunks_are_penalised_unless_b_is_zero() -> None:
    corpus = {"short": _body(pet=1, rent=1), "long": _body(pet=1, rent=20), "x": _body(rent=1)}

    normalised = {h.key: h.score for h in bm25_rank(["pet"], corpus)}
    flat = {h.key: h.score for h in bm25_rank(["pet"], corpus, BM25Params(b=0))}

    assert normalised["short"] > normalised["long"]
    assert flat["short"] == pytest.approx(flat["long"])


def test_title_occurrences_add_weight() -> None:
    corpus = {
        "mentions": TermCounts(body={"pet": 1, "rent": 1}),
        "titled": TermCounts(body={"pet": 1, "rent": 1}, title={"pet": 1}),
        "other": _body(rent=2),
    }

    assert _keys(bm25_rank(["pet"], corpus)) == ["titled", "mentions"]
    no_title = bm25_rank(["pet"], corpus, BM25Params(title_weight=0))
    assert no_title[0].score == pytest.approx(no_title[1].score)


def test_only_matching_chunks_are_returned_with_matched_terms_in_query_order() -> None:
    corpus = {"a": _body(rent=1, late=1), "b": _body(pet=1), "c": _body(deposit=1)}

    hits = bm25_rank(["late", "rent", "parking"], corpus)

    assert _keys(hits) == ["a"]
    assert hits[0].matched_terms == ("late", "rent")


def test_duplicate_query_terms_count_once() -> None:
    corpus = {"a": _body(rent=1), "b": _body(pet=1)}

    assert bm25_rank(["rent", "rent"], corpus)[0].score == bm25_rank(["rent"], corpus)[0].score


def test_ties_keep_corpus_order() -> None:
    corpus = {"third": _body(rent=1), "first": _body(rent=1), "x": _body(pet=1)}

    assert _keys(bm25_rank(["rent"], corpus)) == ["third", "first"]


def test_chunks_without_terms_still_count_towards_idf() -> None:
    small = {"a": _body(pet=1), "b": _body(rent=1)}
    with_empty = {**small, "empty": TermCounts()}

    assert bm25_rank(["pet"], with_empty)[0].score > bm25_rank(["pet"], small)[0].score


@pytest.mark.parametrize("terms", [[], ["pet"]])
def test_empty_query_or_corpus_gives_no_hits(terms: list[str]) -> None:
    corpus = {} if terms else {"a": _body(pet=1)}

    assert bm25_rank(terms, corpus) == []


@pytest.mark.parametrize("kwargs", [{"k1": -0.1}, {"b": -0.1}, {"b": 1.1}, {"title_weight": -1.0}])
def test_invalid_params_are_rejected(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="must be"):
        BM25Params(**kwargs)


def test_term_counts_split_title_and_body_occurrences() -> None:
    counts = term_counts_from_weights(
        [("c1", "late", ["A", "D", "D"]), ("c1", "fee", ["D"]), ("c2", "pet", ["A"])]
    )

    assert counts["c1"] == TermCounts(body={"late": 2, "fee": 1}, title={"late": 1})
    assert counts["c1"].length == 3
    assert counts["c2"] == TermCounts(body={}, title={"pet": 1})
    assert counts["c2"].length == 0
