"""Tests for text normalisation, page extraction and quality warnings."""

import pymupdf
import pytest

from leaselens.ingestion.models import ExtractedPage, WarningCode
from leaselens.ingestion.pdf_extractor import detect_warnings, extract_pages, normalise_text
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf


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
