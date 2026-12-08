"""Unit tests for structure-aware chunking, one rule at a time."""

import pytest

from chunk_helpers import Spec, assert_provenance, footer, header, page
from leaselens.ingestion.chunking import (
    ChunkingConfig,
    chunk_document,
    find_page_furniture,
    parse_marker,
)
from leaselens.ingestion.models import Chunk, ChunkKind, ExtractedPage, WarningCode


def _chunk(pages: list[ExtractedPage], config: ChunkingConfig | None = None) -> list[Chunk]:
    chunks = list(chunk_document(pages, config).chunks)
    assert_provenance(pages, chunks, config)
    return chunks


def _clauses(chunks: list[Chunk]) -> list[tuple[str | None, str | None]]:
    return [(c.section_number, c.section_title) for c in chunks if c.kind is ChunkKind.CLAUSE]


# --- Markers -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("13. Charges for late payment", ("numeric", 13, "13", "Charges for late payment")),
        ("4) Pets", ("numeric", 4, "4", "Pets")),
        ("1.", ("numeric", 1, "1", "")),
        ("SECTION 2.", ("section", 2, "2", "")),
        ("Section 7: Entry", ("section", 7, "7", "Entry")),
        ("ARTICLE IV", ("article", 4, "IV", "")),
        ("Article XIX Notices", ("article", 19, "XIX", "Notices")),
        ("§ 3 Repairs", ("section", 3, "3", "Repairs")),
    ],
)
def test_parse_marker(text: str, expected: tuple[str, int, str, str]) -> None:
    marker = parse_marker(text)
    assert marker is not None
    assert (marker.style, marker.number, marker.label, marker.rest) == expected


@pytest.mark.parametrize(
    "text",
    ["4.2 Subsection", "1,500 dollars", "2027 is the year", "24 C.F.R. 5.628", "(a) item", "Rent"],
)
def test_non_markers(text: str) -> None:
    assert parse_marker(text) is None


# --- Clause boundaries -------------------------------------------------------------------------


def test_numbered_clauses_with_preamble_and_caps_titles() -> None:
    chunks = _chunk(
        [
            page(
                1,
                "RESIDENTIAL LEASE AGREEMENT",
                "This lease is between Landlord and Tenant.",
                "1. TERM. The lease begins on January 1.",
                "It ends on December 31.",
                "2. RENT: Tenant shall pay $1,500 per month.",
                "3. Pets are not allowed.",
            )
        ]
    )

    assert [c.kind for c in chunks] == [ChunkKind.PREAMBLE] + [ChunkKind.CLAUSE] * 3
    assert _clauses(chunks) == [("1", "TERM"), ("2", "RENT"), ("3", None)]
    assert chunks[1].text == "1. TERM. The lease begins on January 1.\nIt ends on December 31."


def test_marker_alone_takes_title_from_next_line() -> None:
    chunks = _chunk(
        [page(1, Spec("1.", bold=True), Spec("RENT:", bold=True), "Tenant shall pay rent.")]
    )

    assert _clauses(chunks) == [("1", "RENT")]
    assert chunks[0].text == "1.\nRENT:\nTenant shall pay rent."


def test_bold_line_and_bold_lead_in_titles() -> None:
    chunks = _chunk(
        [
            page(
                1,
                Spec("1. Charges for Late Payments", bold=True),
                "The Landlord may charge a fee.",
                Spec(
                    "2. Security Deposit. Tenant shall pay a deposit.",
                    bold_prefix="2. Security Deposit.",
                ),
            )
        ]
    )

    assert _clauses(chunks) == [("1", "Charges for Late Payments"), ("2", "Security Deposit")]


def test_colon_lead_in_title_only_when_short() -> None:
    chunks = _chunk(
        [
            page(
                1,
                "1. Reasonable Accommodations: The Landlord agrees to provide them.",
                "2. The Tenant and every member of the household agree that: rent is due.",
            )
        ]
    )

    assert _clauses(chunks) == [("1", "Reasonable Accommodations"), ("2", None)]


@pytest.mark.parametrize(
    ("line", "title"),
    [
        ("1. Security Deposit. Tenant shall pay a deposit.", "Security Deposit"),
        ("1. Use of Premises. The premises are residential.", "Use of Premises"),
        ("1. Rent. Rent is due on the first.", "Rent"),
        ("1. Rent is due monthly. Late fees apply.", None),  # a sentence, not a label
        ("1. The Tenant agrees. Rent is due.", None),
    ],
)
def test_period_lead_in_title_only_for_title_case_labels(line: str, title: str | None) -> None:
    assert _clauses(_chunk([page(1, line)])) == [("1", title)]


def test_bold_sentence_after_marker_is_not_a_title() -> None:
    sentence = "This agreement constitutes the entire contents of the agreement between the parties"
    chunks = _chunk([page(1, Spec("SECTION 1.", bold=True), Spec(sentence, bold=True))])

    assert _clauses(chunks) == [("1", None)]
    assert sentence in chunks[0].text


def test_section_and_article_styles() -> None:
    chunks = _chunk(
        [page(1, "ARTICLE I", "Parties.", "ARTICLE II", "Premises.", "ARTICLE III", "Term.")]
    )

    assert _clauses(chunks) == [("I", None), ("II", None), ("III", None)]


def test_nested_list_restarting_at_one_stays_inside_its_clause() -> None:
    chunks = _chunk(
        [
            page(
                1,
                "1. The Landlord may terminate for:",
                Spec("1. drug-related criminal activity;", x0=100),
                Spec("2. nonpayment of rent.", x0=100),
                "2. The Tenant may terminate with notice.",
            )
        ]
    )

    assert _clauses(chunks) == [("1", None), ("2", None)]
    assert "drug-related criminal activity" in chunks[0].text


def test_nested_list_reaching_the_next_clause_number_stays_nested() -> None:
    chunks = _chunk(
        [
            page(
                1,
                "1. Grounds for termination include:",
                Spec("1. nonpayment;", x0=100),
                Spec("2. damage;", x0=100),  # same number as the next clause, but indented
                Spec("3. nuisance.", x0=100),
                "2. Notices must be in writing.",
            )
        ]
    )

    assert [n for n, _ in _clauses(chunks)] == ["1", "2"]
    assert "2. damage;" in chunks[0].text
    assert chunks[1].text == "2. Notices must be in writing."


def test_exact_next_number_is_accepted_even_if_indented() -> None:
    # Real forms indent individual clauses inconsistently (HUD-92236 clauses 18 and 25).
    chunks = _chunk([page(1, "1. First.", "2. Second.", Spec("3. Third.", x0=110))])

    assert [n for n, _ in _clauses(chunks)] == ["1", "2", "3"]


def test_one_skipped_number_is_accepted_only_when_aligned() -> None:
    aligned = _chunk([page(1, "1. First.", "2. Second.", "4. Fourth.")])
    indented = _chunk([page(1, "1. First.", "2. Second.", Spec("4. A nested item.", x0=110))])

    assert [n for n, _ in _clauses(aligned)] == ["1", "2", "4"]
    assert [n for n, _ in _clauses(indented)] == ["1", "2"]


def test_larger_gaps_are_not_clauses() -> None:
    chunks = _chunk([page(1, "1. First.", "4. Not the next clause.")])

    assert [n for n, _ in _clauses(chunks)] == ["1"]


def test_marker_style_must_match_clause_one() -> None:
    chunks = _chunk([page(1, "SECTION 1.", "Parties.", "2. A numbered item inside section 1.")])

    assert [n for n, _ in _clauses(chunks)] == ["1"]


def test_no_clause_structure_falls_back_to_size_with_warning() -> None:
    pages = [page(1, "5. A list that does not start at one.", "6. More text.", "Plain text.")]

    result = chunk_document(pages)

    assert {c.kind for c in result.chunks} == {ChunkKind.TEXT}
    assert [w.code for w in result.warnings] == [WarningCode.NO_CLAUSE_STRUCTURE]
    assert_provenance(pages, result.chunks)


def test_empty_document_has_no_chunks_and_no_warning() -> None:
    result = chunk_document([page(1), page(2)])

    assert result.chunks == ()
    assert result.warnings == ()


# --- Headers and footers -----------------------------------------------------------------------


def test_repeated_headers_and_footers_are_excluded_from_chunks() -> None:
    pages = [
        page(n, header(f"Page {n} of 3"), f"{n}. Clause {n} text.", footer("Tenant initials ____"))
        for n in (1, 2, 3)
    ]

    chunks = _chunk(pages)

    assert len(find_page_furniture(pages, ChunkingConfig())) == 6
    assert all("Page" not in c.text and "initials" not in c.text for c in chunks)
    assert [n for n, _ in _clauses(chunks)] == ["1", "2", "3"]


def test_repeated_text_in_the_body_is_kept() -> None:
    pages = [
        page(1, header("Page 1 of 2"), "1. See Page 1 of 2 for details."),
        page(2, header("Page 2 of 2"), "Page 2 of 2"),  # body position, not furniture
    ]

    chunks = _chunk(pages)

    assert chunks[0].text == "1. See Page 1 of 2 for details.\nPage 2 of 2"


def test_header_on_too_few_pages_is_kept() -> None:
    pages = [page(1, header("CONFIDENTIAL"), "1. First."), page(2, "2. Second."), page(3, "3. T.")]

    assert find_page_furniture(pages, ChunkingConfig()) == set()


def test_single_page_document_has_no_furniture() -> None:
    assert find_page_furniture([page(1, header("Page 1 of 1"), "Text")], ChunkingConfig()) == set()


# --- Sizes and provenance ----------------------------------------------------------------------


def test_long_clause_is_split_at_sub_items() -> None:
    item = "x" * 280
    pages = [page(1, "1. Termination.", f"(a) {item}", f"(b) {item}", f"(c) {item}", "2. Next.")]

    chunks = _chunk(pages, ChunkingConfig(max_chars=700))
    clause_one = [c for c in chunks if c.section_number == "1"]

    assert [(c.part, c.part_count) for c in clause_one] == [(1, 2), (2, 2)]
    assert clause_one[1].text.startswith("(c)")
    assert all(c.char_count <= 700 for c in chunks)
    assert all(c.section_number == "1" for c in clause_one)


def test_oversized_sub_item_falls_back_to_line_boundaries() -> None:
    lines = [f"line {n} " + "y" * 90 for n in range(10)]
    pages = [page(1, "1. Long clause.", "(a) start", *lines)]

    chunks = _chunk(pages, ChunkingConfig(max_chars=300))

    assert len(chunks) > 1
    assert all(c.char_count <= 300 for c in chunks)


def test_clause_spanning_pages_records_both_pages() -> None:
    pages = [page(1, "1. Begins here", "and continues"), page(2, "onto page two.", "2. Next.")]

    chunks = _chunk(pages)

    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)
    assert chunks[0].end_offset == len("onto page two.")
    assert (chunks[1].page_start, chunks[1].start_offset) == (2, len("onto page two.") + 1)
