"""Unit tests: sentence numbering, page positions, and grounding of model answers."""

import uuid
from dataclasses import dataclass

import pytest

from leaselens.qa.grounding import (
    AnswerStatus,
    ModelAnswer,
    StatementKind,
    ground_answer,
)
from leaselens.qa.sources import (
    MAX_SENTENCE_CHARS,
    PagePosition,
    build_sources,
    line_positions,
    render_sources,
    split_sentences,
)

CHUNK_ID = uuid.UUID(int=1)


@dataclass
class FakeChunk:
    text: str
    page_start: int = 1
    start_offset: int = 0
    page_end: int = 1
    section_number: str | None = "7"
    section_title: str | None = "Security Deposit"
    chunk_index: int = 0
    part: int = 1
    part_count: int = 1
    id: uuid.UUID = CHUNK_ID


def _texts(text: str) -> list[str]:
    return [text[s:e] for s, e in split_sentences(text)]


# --- Sentences ---------------------------------------------------------------------------------


def test_sentences_split_at_terminal_punctuation_across_lines() -> None:
    text = "7. Security Deposit. Tenant pays $500;\nit is returned within 30 days. Questions?"

    assert _texts(text) == [
        "7. Security Deposit.",  # not split after the clause number
        "Tenant pays $500;",
        "it is returned within 30 days.",
        "Questions?",
    ]


def test_abbreviations_do_not_end_sentences() -> None:
    text = "a. Attachment No. 1 - Owner's Certification. See 24 C.F.R. 5.628 and Sec. 4. Done."

    assert _texts(text) == [
        "a. Attachment No. 1 - Owner's Certification.",
        "See 24 C.F.R. 5.628 and Sec. 4. Done.",
    ]


def test_list_markers_do_not_end_sentences() -> None:
    text = (
        "The Tenant agrees to: a. Keep the unit clean; b. Pay rent. (c). Report damage. "
        "iv. Be nice."
    )

    assert _texts(text) == [
        "The Tenant agrees to: a. Keep the unit clean;",
        "b. Pay rent.",
        "(c). Report damage.",
        "iv. Be nice.",
    ]


def test_overlong_sentences_are_split_at_line_breaks_then_hard_wrapped() -> None:
    line = "word " * 50  # 250 chars, no terminal punctuation
    text = f"{line}\n{line}\n{'x' * (MAX_SENTENCE_CHARS + 50)}"

    spans = split_sentences(text)

    assert all(end - start <= MAX_SENTENCE_CHARS for start, end in spans)
    assert "".join(text[s:e] for s, e in spans).replace("\n", "") == text.replace("\n", "")


# --- Page positions ----------------------------------------------------------------------------


def test_line_positions_skip_headers_and_cross_pages() -> None:
    pages = {
        1: "Lease header\nPreamble line\n7. Deposit is $500.\nReturned in",
        2: "Lease header\n30 days.\n8. Pets.",
    }
    chunk = FakeChunk(
        text="7. Deposit is $500.\nReturned in\n30 days.",
        start_offset=len("Lease header\nPreamble line\n"),
        page_end=2,
    )

    positions = line_positions(chunk, pages)

    assert positions == [
        (0, PagePosition(1, 27)),
        (20, PagePosition(1, 47)),
        (32, PagePosition(2, 13)),  # the repeated header on page 2 was skipped
    ]


def test_line_positions_reject_a_chunk_that_does_not_match_its_pages() -> None:
    with pytest.raises(ValueError, match="does not match"):
        line_positions(FakeChunk(text="Not on the page"), {1: "Something else"})


def test_sentences_carry_exact_page_offsets() -> None:
    page = "Header\n7. Security Deposit. Tenant pays $500;\nit is returned within 30 days."
    chunk = FakeChunk(text=page.split("\n", 1)[1], start_offset=7)

    [source] = build_sources([chunk], {1: page})

    for sentence in source.sentences:
        assert sentence.start.page == sentence.end.page == 1
        assert page[sentence.start.offset : sentence.end.offset] == sentence.text
    assert [s.id for s in source.sentences] == ["1.1", "1.2", "1.3"]


def test_rendered_sources_show_heading_ids_and_single_line_sentences() -> None:
    chunk = FakeChunk(text="Tenant pays $500;\nit is returned.", page_end=2)
    pages = {1: "Tenant pays $500;\nit is returned.", 2: ""}

    rendered = render_sources(build_sources([chunk], pages))

    assert rendered == (
        '<source id="1" title="Section 7: Security Deposit (pages 1-2)">\n'
        "[1.1] Tenant pays $500;\n"
        "[1.2] it is returned.\n"
        "</source>"
    )


# --- Grounding ---------------------------------------------------------------------------------


@pytest.fixture
def sources() -> list:  # type: ignore[type-arg]
    page = "The deposit is $500. It is returned within 30 days."
    return build_sources([FakeChunk(text=page)], {1: page})


def _answer(*statements: tuple[str, str, list[str]], status: str = "answered") -> ModelAnswer:
    return ModelAnswer.model_validate(
        {
            "status": status,
            "statements": [{"text": t, "kind": k, "sentence_ids": ids} for t, k, ids in statements],
        }
    )


def test_valid_citations_are_resolved_to_the_lease_text(sources: list) -> None:  # type: ignore[type-arg]
    answer = ground_answer(_answer(("Deposit is $500.", "lease_says", ["1.1"])), sources)

    [statement] = answer.statements
    assert answer.grounded
    assert statement.verified
    assert [c.text for c in statement.citations] == ["The deposit is $500."]


def test_made_up_ids_are_dropped_and_counted(sources: list) -> None:  # type: ignore[type-arg]
    answer = ground_answer(
        _answer(("It is $500.", "lease_says", ["1.1", "9.9", "[1.1]", "1.2 "])), sources
    )

    assert [c.id for c in answer.statements[0].citations] == ["1.1", "1.2"]
    assert answer.invalid_citations == 1


def test_uncited_lease_claims_are_unverified_and_ungrounded(sources: list) -> None:  # type: ignore[type-arg]
    answer = ground_answer(
        _answer(
            ("The landlord pays interest.", "lease_says", ["4.2"]),
            ("Ask the landlord.", "explanation", []),
        ),
        sources,
    )

    lease_claim, explanation = answer.statements
    assert lease_claim.kind is StatementKind.LEASE_SAYS
    assert not lease_claim.verified
    assert explanation.verified  # makes no claim about the lease
    assert not answer.grounded


def test_not_in_lease_answers_pass_through(sources: list) -> None:  # type: ignore[type-arg]
    answer = ground_answer(
        _answer(("The lease does not mention pools.", "explanation", []), status="not_in_lease"),
        sources,
    )

    assert answer.status is AnswerStatus.NOT_IN_LEASE
    assert not answer.grounded
