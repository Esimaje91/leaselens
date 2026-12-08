"""Page-level text extraction from an opened PDF.

Text is kept as faithful to the document as possible, because later phases quote it back to the
user as citations. Normalisation only fixes encoding artefacts and whitespace. It never rewrites
words. Removing repeated headers and footers is a chunking concern (see ``chunking.py``).

Page text is built line by line from MuPDF's layout output, so every ``TextLine`` knows its exact
character offset in the page text. That is what makes chunk citations precise.
"""

import re
from collections.abc import Sequence
from itertools import takewhile
from typing import Any

import pymupdf

from leaselens.ingestion.errors import ExtractionError
from leaselens.ingestion.models import ExtractedPage, ExtractionWarning, TextLine, WarningCode

# MuPDF's default text flags *preserve* ligature glyphs (e.g. U+FB01 'fi');
# clear that bit so they expand to plain letters.
EXTRACTION_FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES

_CHARACTER_FIXES = str.maketrans(
    {
        # Ligatures that survive in the text layer itself (not as font glyphs).
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "st",
        "\ufb06": "st",
        # Invisible characters that break search and matching.
        "\u00ad": None,  # soft hyphen
        "\u200b": None,  # zero-width space
        "\u200c": None,  # zero-width non-joiner
        "\u200d": None,  # zero-width joiner
        "\ufeff": None,  # byte-order mark
    }
)
# Spaces, tabs, form/vertical feeds, non-breaking and other Unicode spaces (not newlines).
_HORIZONTAL_WHITESPACE = re.compile(r"[ \t\f\v\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
_EXCESS_BLANK_LINES = re.compile(r"\n{3,}")


def normalise_text(raw: str) -> str:
    """Clean up encoding and whitespace artefacts while keeping line structure."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").translate(_CHARACTER_FIXES)
    lines = (_HORIZONTAL_WHITESPACE.sub(" ", line).strip() for line in text.split("\n"))
    return _EXCESS_BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def extract_pages(document: pymupdf.Document) -> tuple[ExtractedPage, ...]:
    """Extract normalised text for every page, numbered from 1.

    Text comes out in content-stream order (the order the PDF's author wrote it), which is
    usually reading order for single-column leases. Sorting by position can interleave columns.
    """
    pages: list[ExtractedPage] = []
    for index in range(document.page_count):
        page_number = index + 1
        try:
            page: pymupdf.Page = document.load_page(index)
            layout = page.get_text("dict", flags=EXTRACTION_FLAGS)
            image_count = len(page.get_images())
        except RuntimeError as exc:  # MuPDF raises RuntimeError subclasses for low-level failures
            raise ExtractionError(f"Failed to extract text from page {page_number}.") from exc
        text, lines = build_page_text(layout)
        pages.append(
            ExtractedPage(
                page_number=page_number,
                text=text,
                image_count=image_count,
                lines=lines,
                height=float(page.rect.height),
            )
        )
    return tuple(pages)


def build_page_text(layout: dict[str, Any]) -> tuple[str, tuple[TextLine, ...]]:
    """Turn MuPDF's ``get_text("dict")`` output into page text plus per-line layout.

    Each non-empty visual line is normalised and joined with "\n". Empty lines are dropped.
    """
    lines: list[TextLine] = []
    offset = 0
    for block in layout.get("blocks", []):
        if block.get("type") != 0:  # 0 = text block; 1 = image block
            continue
        for raw_line in block.get("lines", []):
            spans: list[dict[str, Any]] = [s for s in raw_line.get("spans", []) if s.get("text")]
            text = normalise_text("".join(s["text"] for s in spans))
            if not text:
                continue
            visible = [s for s in spans if s["text"].strip()]
            leading_bold = takewhile(lambda s: _is_bold(s) or not s["text"].strip(), spans)
            x0, y0, _, y1 = raw_line["bbox"]
            lines.append(
                TextLine(
                    text=text,
                    start=offset,
                    bold=all(_is_bold(s) for s in visible),
                    bold_prefix=normalise_text("".join(s["text"] for s in leading_bold)),
                    font_size=max(float(s["size"]) for s in visible),
                    x0=float(x0),
                    y0=float(y0),
                    y1=float(y1),
                )
            )
            offset += len(text) + 1  # +1 for the "\n" separator
    return "\n".join(line.text for line in lines), tuple(lines)


_BOLD_FONT_NAME = re.compile(r"bold|black|heavy|semibold|demi", re.IGNORECASE)


def _is_bold(span: dict[str, Any]) -> bool:
    # Some PDFs set the bold flag; others only say so in the font name (e.g. "Arial-BoldMT").
    return bool(span.get("flags", 0) & pymupdf.TEXT_FONT_BOLD) or bool(
        _BOLD_FONT_NAME.search(str(span.get("font", "")))
    )


def detect_warnings(
    pages: Sequence[ExtractedPage], *, was_repaired: bool
) -> tuple[ExtractionWarning, ...]:
    """Report quality problems to the user instead of silently returning less text."""
    warnings: list[ExtractionWarning] = []

    if was_repaired:
        warnings.append(
            ExtractionWarning(
                code=WarningCode.PDF_REPAIRED,
                message=(
                    "The PDF was damaged and had to be repaired while reading it. "
                    "Some content may be missing; compare against the original document."
                ),
            )
        )

    scanned = tuple(p.page_number for p in pages if not p.has_text and p.image_count > 0)
    if scanned:
        warnings.append(
            ExtractionWarning(
                code=WarningCode.NO_TEXT_LAYER,
                message=(
                    f"{_pages_label(scanned)} contain images but no extractable text and may be "
                    "scanned. Their content is not included."
                ),
                pages=scanned,
            )
        )

    blank = tuple(p.page_number for p in pages if not p.has_text and p.image_count == 0)
    if blank:
        warnings.append(
            ExtractionWarning(
                code=WarningCode.BLANK_PAGE,
                message=(
                    f"{_pages_label(blank)} contain no extractable text. They may be intentionally "
                    "blank, or contain text drawn as graphics."
                ),
                pages=blank,
            )
        )

    return tuple(warnings)


def _pages_label(page_numbers: Sequence[int]) -> str:
    return f"Page(s) {', '.join(str(n) for n in page_numbers)}"
