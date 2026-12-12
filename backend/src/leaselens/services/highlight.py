"""Map a character range of a stored page's text to rectangles on the PDF page.

Citations carry (page, start offset, end offset) into the page text we extracted at upload. To
highlight them in a PDF viewer we need positions on the page: the page is re-extracted from the
stored PDF (same code, so the same text), and each line the range touches contributes a rectangle.
A whole line uses the line's box; part of a line is located with MuPDF's text search within that
line, falling back to a proportional estimate (reported as ``exact = False``). Rectangles are
returned as the page is displayed: rotated pages are accounted for.
"""

from dataclasses import dataclass

import pymupdf

from leaselens.ingestion.models import TextLine
from leaselens.ingestion.pdf_extractor import extract_page
from leaselens.services.errors import (
    InvalidTextRangeError,
    PageNotFoundError,
    StoredTextMismatchError,
)


@dataclass(frozen=True, slots=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True, slots=True)
class Highlight:
    page: int
    width: float  # page size in PDF points, to scale rectangles to the rendered page
    height: float
    rects: tuple[Rect, ...]
    exact: bool


def highlight_range(
    document: pymupdf.Document, page_number: int, stored_text: str, start: int, end: int
) -> Highlight:
    if not 1 <= page_number <= document.page_count:
        raise PageNotFoundError(f"The document has no page {page_number}.")
    if not 0 <= start < end <= len(stored_text):
        raise InvalidTextRangeError(
            f"Range {start}-{end} is outside page {page_number}'s text (length {len(stored_text)})."
        )
    extracted = extract_page(document, page_number)
    if extracted.text != stored_text:
        raise StoredTextMismatchError(
            "This document was processed by an older version of the text extractor, so citations "
            "can't be located on the page. Delete and re-upload it to fix this."
        )
    page = document.load_page(page_number - 1)
    rects: list[Rect] = []
    exact = True
    for line in extracted.lines:
        if line.end <= start or line.start >= end:
            continue
        rect, line_exact = _line_part(page, line, max(start, line.start), min(end, line.end))
        rects.append(rect)
        exact = exact and line_exact
    return Highlight(
        page=page_number,
        width=float(page.rect.width),
        height=float(page.rect.height),
        rects=tuple(_as_displayed(page, r) for r in rects),
        exact=exact,
    )


def _as_displayed(page: pymupdf.Page, rect: Rect) -> Rect:
    """Text positions are in the unrotated page's coordinates; viewers draw the page rotated.
    (Crop-box offsets need nothing: positions are already relative to the visible area.)"""
    if not page.rotation:
        return rect
    shown = pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y1) * page.rotation_matrix
    shown.normalize()
    return Rect(shown.x0, shown.y0, shown.x1, shown.y1)


def _line_part(page: pymupdf.Page, line: TextLine, start: int, end: int) -> tuple[Rect, bool]:
    width = line.x1 - line.x0
    if start <= line.start and end >= line.end:
        return Rect(line.x0, line.y0, line.x1, line.y1), True
    fraction_start = (start - line.start) / max(len(line.text), 1)
    fraction_end = (end - line.start) / max(len(line.text), 1)
    estimate = Rect(
        line.x0 + width * fraction_start, line.y0, line.x0 + width * fraction_end, line.y1
    )
    part = line.text[start - line.start : end - line.start].strip()
    if part:
        clip = pymupdf.Rect(line.x0 - 2, line.y0 - 2, line.x1 + 2, line.y1 + 2)
        hits = page.search_for(part, clip=clip)
        if hits:
            # The same words can occur twice on a line: take the hit nearest the estimate.
            best = min(hits, key=lambda h: abs(h.x0 - estimate.x0))
            return Rect(best.x0, line.y0, best.x1, line.y1), True
    return estimate, False
