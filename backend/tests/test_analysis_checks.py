"""Unit tests for the analysis safeguards and validation (no database, no model)."""

import uuid
from dataclasses import dataclass

import pytest

from leaselens.analysis.analyser import _batches, validate_flags, validate_key_term
from leaselens.analysis.checks import legal_conclusion, unsupported_figures
from leaselens.analysis.fields import FIELDS
from leaselens.analysis.schema import FieldStatus, ModelField, ModelFlags
from leaselens.qa.sources import Source, build_sources

RENT = next(f for f in FIELDS if f.key == "rent")


CHUNK_ID = uuid.UUID(int=7)


@dataclass
class FakeChunk:
    text: str
    section_number: str | None = "2"
    section_title: str | None = "Rent"
    page_start: int = 1
    start_offset: int = 0
    page_end: int = 1
    chunk_index: int = 0
    part: int = 1
    part_count: int = 1
    id: uuid.UUID = CHUNK_ID


def _sources(text: str) -> list[Source]:
    return build_sources([FakeChunk(text)], {1: text})


# --- Legal conclusions -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This clause is illegal.",
        "The fee is unenforceable in most states.",
        "That term would be void.",
        "It violates state law.",
        "Charging this is against the law.",
    ],
)
def test_legal_conclusions_are_detected(text: str) -> None:
    assert legal_conclusion(text)


@pytest.mark.parametrize(
    "text",
    [
        "Deposits are handled as State law requires, according to the lease.",
        "The tenant must not violate the house rules.",
        "Ask whether this fee is negotiable.",
    ],
)
def test_ordinary_language_is_not_a_legal_conclusion(text: str) -> None:
    assert legal_conclusion(text) is None


# --- Figures -----------------------------------------------------------------------------------


def test_figures_must_appear_in_the_cited_text() -> None:
    cited = ["pay a $200.00 minimum cleaning fee", "rent of $1,500 per month due on the 1st"]

    assert unsupported_figures("A $200 fee; rent is $1500 due on the 1st.", cited) == []
    assert unsupported_figures("Rent is $1,650 and the deposit $500.", cited) == ["500", "1650"]
    assert unsupported_figures("No figures here.", []) == []


# --- Key-term validation -----------------------------------------------------------------------


def test_stated_term_keeps_valid_citations() -> None:
    sources = _sources("2. Rent. Rent is $685 per month.")
    answer = ModelField(
        status="stated", summary="Rent is $685 a month.", sentence_ids=["1.2", "9.9"]
    )

    term = validate_key_term(RENT, answer, sources)

    assert term.status is FieldStatus.STATED
    assert [c.text for c in term.citations] == ["Rent is $685 per month."]
    assert term.notices == ["1 cited sentence ID(s) did not exist and were removed."]


def test_blank_form_with_an_invented_amount_is_flagged() -> None:
    sources = _sources("2. Rent. Rent amount: $ ________ per month.")
    answer = ModelField(
        status="blank_in_form", summary="Rent is $1,200 per month.", sentence_ids=["1.2"]
    )

    term = validate_key_term(RENT, answer, sources)

    assert term.status is FieldStatus.BLANK_IN_FORM
    assert term.notices == [
        "The summary contains figures not found in the cited lease text: 1200. "
        "Check them against the lease."
    ]


def test_clause_number_is_not_an_invented_figure() -> None:
    sources = _sources("2. Rent. Rent amount: $ ________ per month.")
    answer = ModelField(
        status="blank_in_form", summary="Section 2 leaves the amount blank.", sentence_ids=["1.2"]
    )

    assert validate_key_term(RENT, answer, sources).notices == []


def test_uncited_claims_become_unclear_and_legal_conclusions_are_removed() -> None:
    answer = ModelField(status="stated", summary="This rent clause is illegal.", sentence_ids=[])

    term = validate_key_term(RENT, answer, _sources("Rent is due."))

    assert term.status is FieldStatus.UNCLEAR
    assert term.summary == ""
    assert term.notices == [
        "Marked 'stated' without a valid citation, so shown as unclear.",
        "The summary was removed because it stated a legal conclusion ('illegal').",
    ]


# --- Flags and batching ------------------------------------------------------------------------


def test_flags_need_citations_and_no_legal_conclusions() -> None:
    sources = _sources("Late fee of $25 applies.")
    answer = ModelFlags.model_validate(
        {
            "flags": [
                {
                    "category": "deadline_or_penalty",
                    "sentence_ids": ["1.1"],
                    "reason": "A fee applies.",
                    "question_to_ask": "When?",
                },
                {
                    "category": "one_sided",
                    "sentence_ids": [],
                    "reason": "Uncited.",
                    "question_to_ask": "?",
                },
                {
                    "category": "unusual",
                    "sentence_ids": ["1.1"],
                    "reason": "This is unlawful.",
                    "question_to_ask": "?",
                },
            ]
        }
    )

    flags, dropped = validate_flags(answer, sources)

    assert [f.reason for f in flags] == ["A fee applies."]
    assert dropped == 2


def test_batches_respect_size_and_count_limits() -> None:
    chunks = [FakeChunk("x" * 2000, chunk_index=i) for i in range(7)]

    sizes = [len(b) for b in _batches(chunks)]

    assert sizes == [2, 2, 2, 1]  # 5,000-character limit
    small = [FakeChunk("x", chunk_index=i) for i in range(7)]
    assert [len(b) for b in _batches(small)] == [5, 2]


def test_parts_of_a_clause_stay_in_one_batch() -> None:
    chunks = [
        FakeChunk("x" * 3000, section_number="6", chunk_index=0),
        FakeChunk("x" * 1500, section_number="7", part=1, part_count=2, chunk_index=1),
        FakeChunk("x" * 1500, section_number="7", part=2, part_count=2, chunk_index=2),
        FakeChunk("x" * 100, section_number="8", chunk_index=3),
    ]

    batches = _batches(chunks)

    # Clause 7 doesn't fit beside clause 6, so both its parts move to the next batch together.
    assert [[c.chunk_index for c in b] for b in batches] == [[0], [1, 2, 3]]
