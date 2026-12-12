"""Unit tests for the analysis safeguards and validation (no database, no model)."""

import uuid
from dataclasses import dataclass

import pytest

from leaselens.analysis.analyser import _batches, validate_flags, validate_key_term
from leaselens.analysis.checks import (
    find_quote,
    landlord_duty,
    legal_conclusion,
    names_deadline_or_penalty,
    unsupported_figures,
)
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


def _flag(**overrides: str) -> dict[str, str]:
    flag = {
        "category": "deadline_or_penalty",
        "sentence_id": "1.1",
        "quote": "Late fee of $25",
        "who_must_act": "tenant",
        "topic": "Late rent fee",
        "question_to_ask": "When does the late fee start?",
    }
    return flag | overrides


def _validate(text: str, *flags: dict[str, str]) -> tuple[list[str], int]:
    answer = ModelFlags.model_validate({"flags": list(flags)})
    kept, dropped = validate_flags(answer, _sources(text))
    return [f.quote for f in kept], dropped


def test_a_flag_keeps_the_lease_wording_of_its_quote() -> None:
    sentence = "A late fee of $25 is due if rent is not paid by the 5th."
    answer = ModelFlags.model_validate({"flags": [_flag(quote="late FEE of $25 is due.")]})

    [flag], dropped = validate_flags(answer, _sources(sentence))

    assert dropped == 0
    assert flag.quote == "late fee of $25 is due"  # as the lease writes it
    assert flag.topic == "Late rent fee"
    assert [c.text for c in flag.citations] == [sentence]


@pytest.mark.parametrize(
    "flag",
    [
        _flag(sentence_id="9.9"),  # no such sentence
        _flag(quote="Late fee of $50"),  # not what the lease says
        _flag(quote="rent is paid late"),  # paraphrase
        _flag(quote="the Landlord shall"),  # quote shows no deadline or charge
        _flag(who_must_act="landlord"),  # a landlord's duty as the tenant's
        _flag(topic="This fee is unlawful"),  # legal conclusion
        _flag(question_to_ask="Is the fee really $40?"),  # figure not in the lease
        _flag(topic="A very long topic that goes on for far too many words here"),
        _flag(category="blank_or_incomplete"),  # the quote has no blank
    ],
)
def test_flags_failing_a_check_are_dropped(flag: dict[str, str]) -> None:
    text = "Late fee of $25 applies; the Landlord shall send notice."

    assert _validate(text, flag) == ([], 1)


def test_one_flag_per_sentence() -> None:
    assert _validate("Late fee of $25 applies.", _flag(), _flag(topic="Fee")) == (
        ["Late fee of $25"],
        1,
    )


def test_blank_flags_must_quote_a_blank_whatever_its_length() -> None:
    text = "Rent is payable at ______________ to the Landlord."
    blank = _flag(category="blank_or_incomplete", quote="payable at ____ to", topic="Where to pay")

    assert _validate(text, blank) == (["payable at ______________ to"], 0)


def test_find_quote_tolerates_only_faithful_differences() -> None:
    text = "Tenant\u2019s notice \u2013 30 days \u2013 is required.\nIt is due by the 1st."

    assert find_quote('"tenant\'s notice - 30 days"', text) == "Tenant\u2019s notice \u2013 30 days"
    assert find_quote("is required. It is", text) == "is required.\nIt is"
    assert find_quote("Tenants notice", text) is None
    assert find_quote("____", "Name: ____") is None  # a bare blank quotes nothing


def test_a_landlord_duty_is_not_a_tenant_deadline_even_if_the_model_says_so() -> None:
    text = "LANDLORD agrees to give 30 days written notice of any such adjustment to the TENANT."
    duty = _flag(quote="LANDLORD agrees to give 30 days written notice", who_must_act="tenant")

    assert _validate(text, duty) == ([], 1)
    assert landlord_duty("The Landlord shall refund the deposit within 30 days")
    assert not landlord_duty("the Landlord may charge a late fee, not to exceed $5")
    assert not landlord_duty("the Tenant agrees to give 30 days notice")


def test_deadline_wording() -> None:
    assert names_deadline_or_penalty("within 30 days")
    assert names_deadline_or_penalty("a charge of")
    assert not names_deadline_or_penalty("If problems with pets occur")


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
