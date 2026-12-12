"""Tests for text normalisation, page extraction and quality warnings."""

import pymupdf
import pytest

from leaselens.ingestion.models import ExtractedPage, WarningCode
from leaselens.ingestion.pdf_extractor import detect_warnings, extract_pages, normalise_text
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import extract_pdf_document
from pdf_factory import SAMPLE_LEASE_PAGES, make_fillable_pdf, make_pdf

LIMITS = UploadLimits(max_bytes=10 * 1024 * 1024, max_pages=10)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("of\ufb01ce \ufb02oor", "office floor"),  # ligatures expanded
        ("non\u00a0breaking", "non breaking"),  # NBSP -> space
        ("too    many \t spaces", "too many spaces"),  # horizontal runs collapsed
        ("line one\r\nline two\rline three", "line one\nline two\nline three"),
        ("para one\n\n\n\n\npara two", "para one\n\npara two"),  # max one blank line
        ("agree\u00adment\u200b", "agreement"),  # invisible characters removed
        ("  trailing   \n  leading", "trailing\nleading"),
        ("\n\n  \n", ""),
    ],
)
def test_normalise_text(raw: str, expected: str) -> None:
    assert normalise_text(raw) == expected


def test_normalise_text_preserves_wording_and_punctuation() -> None:
    clause = "Tenant shall pay $1,500.00 (fifteen hundred dollars) on the 1st\u2014no grace."
    assert normalise_text(clause) == clause


def test_extract_pages_numbers_pages_from_one_in_order() -> None:
    with pymupdf.open(stream=make_pdf(SAMPLE_LEASE_PAGES), filetype="pdf") as document:
        pages = extract_pages(document)

    assert [page.page_number for page in pages] == [1, 2, 3]
    for page, expected_text in zip(pages, SAMPLE_LEASE_PAGES, strict=True):
        assert page.text == expected_text
        assert page.char_count == len(expected_text)
        assert page.has_text


def test_extract_pages_reports_images_and_missing_text() -> None:
    data = make_pdf(["Clause text", "", ""], image_pages={2})
    with pymupdf.open(stream=data, filetype="pdf") as document:
        pages = extract_pages(document)

    assert [(p.has_text, p.image_count) for p in pages] == [(True, 0), (False, 1), (False, 0)]


def _page(number: int, text: str = "", images: int = 0) -> ExtractedPage:
    return ExtractedPage(page_number=number, text=text, image_count=images)


class TestDetectWarnings:
    def test_clean_document_has_no_warnings(self) -> None:
        assert detect_warnings([_page(1, "a"), _page(2, "b", images=1)], was_repaired=False) == ()

    def test_image_only_pages_flagged_as_no_text_layer(self) -> None:
        pages = [_page(1, "a"), _page(2, images=1), _page(3, images=2)]
        (warning,) = detect_warnings(pages, was_repaired=False)

        assert warning.code is WarningCode.NO_TEXT_LAYER
        assert warning.pages == (2, 3)
        assert "Page(s) 2, 3" in warning.message

    def test_empty_pages_flagged_as_blank(self) -> None:
        (warning,) = detect_warnings([_page(1, "a"), _page(2)], was_repaired=False)

        assert warning.code is WarningCode.BLANK_PAGE
        assert warning.pages == (2,)

    def test_repaired_document_flagged_at_document_level(self) -> None:
        (warning,) = detect_warnings([_page(1, "a")], was_repaired=True)

        assert warning.code is WarningCode.PDF_REPAIRED
        assert warning.pages == ()


def test_line_layout_offsets_index_into_page_text() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "1. RENT", fontname="hebo")  # Helvetica-Bold
    page.insert_text((72, 100), "Tenant shall pay rent.", fontname="helv")
    data = document.tobytes()

    with pymupdf.open(stream=data, filetype="pdf") as reopened:
        (extracted,) = extract_pages(reopened)

    assert extracted.text == "1. RENT\nTenant shall pay rent."
    assert [line.text for line in extracted.lines] == ["1. RENT", "Tenant shall pay rent."]
    for line in extracted.lines:
        assert extracted.text[line.start : line.end] == line.text
    assert [line.bold for line in extracted.lines] == [True, False]
    assert extracted.lines[0].bold_prefix == "1. RENT"
    assert extracted.lines[0].y0 < extracted.lines[1].y0
    assert extracted.height == pytest.approx(842, abs=1)  # A4, PyMuPDF's default page size


# --- Filled-in form fields -----------------------------------------------------------------------


def test_filled_form_values_replace_the_blanks_they_sit_on() -> None:
    lines = ["2. Rent. Rent is $__________ per month, due on the ______ day.", "3. Deposit."]
    data = make_fillable_pdf(lines, {0: "1,150.00"}, over_blank=True)

    [page] = extract_pdf_document(data, filename="f.pdf", limits=LIMITS).pages

    assert page.text.split("\n") == [
        "2. Rent. Rent is $1,150.00 per month, due on the ______ day.",
        "3. Deposit.",
    ]


def test_leftover_blanks_after_a_filled_value_are_dropped() -> None:
    # The value fills the first run; the second run (a continuation field left empty) goes too,
    # but a blank after other words ("and pays ____") is a separate question and stays.
    lines = ["Utilities included: __________ ______________ (see 3a) and pays ______."]
    data = make_fillable_pdf(lines, {0: "ALL"}, over_blank=True)

    [page] = extract_pdf_document(data, filename="f.pdf", limits=LIMITS).pages

    assert page.text == "Utilities included: ALL (see 3a) and pays ______."


def test_filled_form_values_off_any_blank_go_after_the_nearest_line() -> None:
    lines = [
        "1. Parties. The Landlord is ____________",
        "and the Tenant is ____________",
        "2. Rent.",
    ]
    data = make_fillable_pdf(lines, {0: "Example Property LLC", 1: "Jordan Rivera"})

    [page] = extract_pdf_document(data, filename="f.pdf", limits=LIMITS).pages

    assert page.text.split("\n") == [
        "1. Parties. The Landlord is ____________",
        "Example Property LLC",
        "and the Tenant is ____________",
        "Jordan Rivera",
        "2. Rent.",
    ]


def test_empty_form_fields_change_nothing() -> None:
    lines = ["1. Parties. The Landlord is ____________", "2. Rent."]

    [with_fields] = extract_pdf_document(
        make_fillable_pdf(lines, {0: ""}), filename="f.pdf", limits=LIMITS
    ).pages
    [without] = extract_pdf_document(
        make_pdf(["placeholder"]), filename="f.pdf", limits=LIMITS
    ).pages

    assert with_fields.text == "\n".join(lines)
    assert without.text == "placeholder"
