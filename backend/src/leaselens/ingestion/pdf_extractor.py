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
    return tuple(extract_page(document, index + 1) for index in range(document.page_count))


def extract_page(document: pymupdf.Document, page_number: int) -> ExtractedPage:
    """Extract one page (1-based). Re-running this on a stored PDF reproduces the stored text,
    which is what lets citations be mapped back to positions on the page."""
    try:
        page: pymupdf.Page = document.load_page(page_number - 1)
        fields = _filled_fields(page)
        if fields:  # character positions are needed to write values into their blanks
            raw = page.get_text("rawdict", flags=EXTRACTION_FLAGS)
            layout = place_form_values(fill_form_blanks(raw, fields), fields)
        else:
            layout = page.get_text("dict", flags=EXTRACTION_FLAGS)
        image_count = len(page.get_images())
    except RuntimeError as exc:  # MuPDF raises RuntimeError subclasses for low-level failures
        raise ExtractionError(f"Failed to extract text from page {page_number}.") from exc
    text, lines = build_page_text(layout)
    return ExtractedPage(
        page_number=page_number,
        text=text,
        image_count=image_count,
        lines=lines,
        height=float(page.rect.height),
    )


FormField = tuple[tuple[float, float, float, float], str]  # (x0, y0, x1, y1), value

# Field types whose value is text a reader sees (checkbox values like "Yes"/"Off" are not).
_TEXT_FIELD_TYPES = {"Text", "ComboBox", "ListBox"}


def _filled_fields(page: pymupdf.Page) -> list[FormField]:
    fields: list[FormField] = []
    for widget in page.widgets() or []:
        value = normalise_text(str(widget.field_value or ""))
        if widget.field_type_string in _TEXT_FIELD_TYPES and value:
            rect = widget.rect
            fields.append(((rect.x0, rect.y0, rect.x1, rect.y1), value))
    return fields


def fill_form_blanks(raw: dict[str, Any], fields: list[FormField]) -> dict[str, Any]:
    """Write filled form-field values into the blanks they sit on, from a ``rawdict`` layout.

    A filled-in lease shows "shall be $1,150.00 per month", but the PDF holds the page text
    "shall be $___ _______ per month" plus, separately, a field containing "1,150.00" drawn over
    the blank. Using character positions, the underscores under each field are replaced by its
    value (or, where the field has no underscores beneath it, the value is inserted at the field's
    position), and the field's own copy of the text is dropped. Fields that sit on no line are left
    for ``place_form_values``. Returns a ``dict``-style layout (spans with ``text``).
    """
    lines = [
        line for block in raw.get("blocks", []) if block.get("type") == 0 for line in block["lines"]
    ]

    def line_text(line: dict[str, Any]) -> str:
        return "".join(c["c"] for span in line["spans"] for c in span["chars"])

    def centre(bbox: Any) -> tuple[float, float]:
        return (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2

    remaining = []
    for rect, value in fields:
        # The field's own text (drawn from its appearance) is a separate line: drop it.
        own = next(
            (
                ln
                for ln in lines
                if normalise_text(line_text(ln)) in value
                and normalise_text(line_text(ln))
                and rect[0] - 2 <= centre(ln["bbox"])[0] <= rect[2] + 2
                and rect[1] - 2 <= centre(ln["bbox"])[1] <= rect[3] + 2
            ),
            None,
        )
        if own is not None:
            lines.remove(own)
        target = _target_line(lines, rect)
        if target is None:
            remaining.append((rect, value, own))
            continue
        _write_into_line(target, rect, value)
    for line in lines:
        _drop_continuation_blanks(line)
    blocks = [{"type": 0, "lines": lines}]
    layout = {**raw, "blocks": blocks}
    for line in lines:
        for span in line["spans"]:
            span["text"] = "".join(c["c"] for c in span.pop("chars"))
    # Unplaced fields keep their text as a separate line for place_form_values to position.
    for _, _, own in remaining:
        if own is not None:
            for span in own["spans"]:
                span["text"] = "".join(c["c"] for c in span.pop("chars"))
            lines.append(own)
    return layout


def _target_line(
    lines: list[dict[str, Any]], rect: tuple[float, float, float, float]
) -> dict[str, Any] | None:
    """The line a field fills: it must overlap the field vertically (by at least half the
    smaller height) and horizontally; a line with underscores under the field wins, then the one
    whose vertical centre is closest to the field's."""
    field_y = (rect[1] + rect[3]) / 2
    best: tuple[bool, float, dict[str, Any]] | None = None
    for line in lines:
        x0, y0, x1, y1 = line["bbox"]
        overlap = min(y1, rect[3]) - max(y0, rect[1])
        if overlap < 0.5 * min(y1 - y0, rect[3] - rect[1]) or x1 < rect[0] or x0 > rect[2]:
            continue
        blanks = any(
            c["c"] == "_" and rect[0] - 3 <= (c["bbox"][0] + c["bbox"][2]) / 2 <= rect[2] + 3
            for span in line["spans"]
            for c in span["chars"]
        )
        distance = abs((y0 + y1) / 2 - field_y)
        if best is None or (not best[0] and blanks) or (blanks == best[0] and distance < best[1]):
            best = (blanks, distance, line)
    return best[2] if best else None


def _write_into_line(
    line: dict[str, Any], rect: tuple[float, float, float, float], value: str
) -> None:
    """Replace the underscores under ``rect`` (and the spaces between them) with ``value``, or
    insert ``value`` at ``rect``'s left edge when there are no underscores beneath it."""
    chars = [(span, c) for span in line["spans"] for c in span["chars"]]
    covered = [
        i
        for i, (_, c) in enumerate(chars)
        if c["c"] == "_" and rect[0] - 3 <= (c["bbox"][0] + c["bbox"][2]) / 2 <= rect[2] + 3
    ]
    if covered:
        first, last = covered[0], covered[-1]
    else:
        first = next(
            (i for i, (_, c) in enumerate(chars) if (c["bbox"][0] + c["bbox"][2]) / 2 > rect[0]),
            len(chars),
        )
        last = first - 1  # insert, replacing nothing
    span = chars[first][0] if first < len(chars) else line["spans"][-1]
    template = dict(chars[min(first, len(chars) - 1)][1]) if chars else {"bbox": rect}
    text = value if covered else f" {value} "
    new_chars = [{**template, "c": ch, "bbox": rect, "filled": True} for ch in text]
    doomed = {id(c) for _, c in chars[first : last + 1]}
    position = (
        next(
            (k for k, c in enumerate(span["chars"]) if id(c) == id(chars[first][1])),
            len(span["chars"]),
        )
        if first < len(chars)
        else len(span["chars"])
    )
    span["chars"][position:position] = new_chars
    for s in line["spans"]:
        s["chars"] = [c for c in s["chars"] if id(c) not in doomed]


def _drop_continuation_blanks(line: dict[str, Any]) -> None:
    """Remove underscore runs that directly continue a filled value on the same line.

    Forms often split one answer over several adjacent fields ("utilities included: ____ ____");
    when the first is filled, the rest staying empty only means the answer was short. Left in
    place, "ALL ______" reads as blank to the model. Only runs separated from the value by spaces
    are removed; a blank after any other text (a separate question) is kept.
    """
    chars = [c for span in line["spans"] for c in span["chars"]]
    doomed: set[int] = set()
    i = 0
    while i < len(chars):
        if not (chars[i].get("filled") and (i + 1 == len(chars) or not chars[i + 1].get("filled"))):
            i += 1
            continue
        j = i + 1  # just after the end of a filled value
        while True:
            k = j
            while k < len(chars) and chars[k]["c"].isspace():
                k += 1
            if k == len(chars) or chars[k]["c"] != "_":
                break
            end = k
            while end < len(chars) and chars[end]["c"] == "_":
                end += 1
            doomed.update(id(c) for c in chars[j:end])  # the gap and the run
            j = end
        i = j
    if doomed:
        for span in line["spans"]:
            span["chars"] = [c for c in span["chars"] if id(c) not in doomed]
        # Keep a space between the value and whatever follows.
        for span in line["spans"]:
            for idx, c in enumerate(span["chars"][:-1]):
                nxt = span["chars"][idx + 1]
                if c.get("filled") and not nxt.get("filled") and not nxt["c"].isspace():
                    span["chars"].insert(idx + 1, {**c, "c": " ", "filled": False})
                    break


def place_form_values(layout: dict[str, Any], fields: list[FormField]) -> dict[str, Any]:
    """Move the text of filled form fields next to the blanks they fill.

    PDF viewers draw form fields as a separate layer on top of the page, and MuPDF returns that
    layer's text after the page's own content, so on a filled-in lease "Jordan Rivera" would come
    out at the bottom of the page, far from "between ____ as LANDLORD". Each field's text line is
    removed from where it was emitted and inserted after the last page line that starts at or
    above the field's vertical centre: the line holding its blank. Fields on the same line keep
    left-to-right order. Pages without filled fields are returned unchanged.
    """
    if not fields:
        return layout
    lines = [
        line
        for block in layout.get("blocks", [])
        if block.get("type") == 0
        for line in block.get("lines", [])
    ]

    def text(line: dict[str, Any]) -> str:
        return normalise_text("".join(s.get("text", "") for s in line.get("spans", [])))

    def inside(line: dict[str, Any], rect: tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = line["bbox"]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return bool(rect[0] - 2 <= cx <= rect[2] + 2 and rect[1] - 2 <= cy <= rect[3] + 2)

    placed: list[tuple[float, float, dict[str, Any]]] = []  # (centre y, x0, line)
    for rect, value in fields:
        for line in lines:
            line_text = text(line)
            if line_text and line_text in value and inside(line, rect):
                lines.remove(line)
                placed.append(((rect[1] + rect[3]) / 2, rect[0], line))
                break
    if not placed:
        return layout

    ordered = list(lines)
    inserted_after: dict[int, int] = {}  # anchor index -> lines already inserted after it
    for centre, _, field_line in sorted(placed, key=lambda item: (item[0], item[1])):
        anchor = max((i for i, line in enumerate(lines) if line["bbox"][1] <= centre), default=-1)
        position = ordered.index(lines[anchor]) + 1 if anchor >= 0 else 0
        position += inserted_after.get(anchor, 0)
        ordered.insert(position, field_line)
        inserted_after[anchor] = inserted_after.get(anchor, 0) + 1
    return {**layout, "blocks": [{"type": 0, "lines": ordered}]}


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
            x0, y0, x1, y1 = raw_line["bbox"]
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
                    x1=float(x1),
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
