"""Internal data types produced by the ingestion pipeline.

These are deliberately separate from the API schemas in ``leaselens.schemas``: later phases will add
fields (layout blocks, fonts, chunk boundaries) here without changing the public API.
"""

from dataclasses import dataclass
from enum import StrEnum


class WarningCode(StrEnum):
    NO_TEXT_LAYER = "no_text_layer"  # page has images but no text: probably a scan
    BLANK_PAGE = "blank_page"  # page has neither text nor images
    PDF_REPAIRED = "pdf_repaired"  # file was damaged and MuPDF reconstructed it
    NO_CLAUSE_STRUCTURE = "no_clause_structure"  # no numbered clauses found; split by size


@dataclass(frozen=True, slots=True)
class TextLine:
    """One visual line of a page, with the layout cues the chunker uses."""

    text: str  # normalised, exactly as it appears in the page text
    start: int  # offset of the first character within ExtractedPage.text
    bold: bool  # every visible span on the line is bold
    bold_prefix: str  # leading bold text (e.g. "4. Security Deposit."), "" if none
    font_size: float
    x0: float  # left edge, in PDF points
    y0: float  # top edge (PDF y grows downwards in MuPDF)
    y1: float  # bottom edge
    x1: float = 0.0  # right edge (used for highlighting)

    @property
    def end(self) -> int:
        return self.start + len(self.text)


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    page_number: int  # 1-based, matching what a reader sees in a PDF viewer
    text: str  # normalised lines joined by "\n"; empty if the page has no extractable text
    image_count: int
    lines: tuple[TextLine, ...] = ()  # layout of each line; offsets index into ``text``
    height: float = 0.0  # page height in points

    @property
    def char_count(self) -> int:
        return len(self.text)

    @property
    def has_text(self) -> bool:
        return bool(self.text)


@dataclass(frozen=True, slots=True)
class ExtractionWarning:
    code: WarningCode
    message: str
    pages: tuple[int, ...] = ()  # empty for document-level warnings


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    filename: str
    sha256: str
    pages: tuple[ExtractedPage, ...]
    warnings: tuple[ExtractionWarning, ...]

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def total_characters(self) -> int:
        return sum(page.char_count for page in self.pages)


class ChunkKind(StrEnum):
    PREAMBLE = "preamble"  # text before the first numbered clause (title, parties, recitals)
    CLAUSE = "clause"  # a numbered clause, or one part of a long one
    TEXT = "text"  # no clause structure was detected; split by size


@dataclass(frozen=True, slots=True)
class Chunk:
    """A retrieval unit: ideally one clause, with exact provenance in the source pages."""

    index: int  # 0-based position in the document
    kind: ChunkKind
    section_number: str | None  # as numbered in the lease: "13", "2" (SECTION 2), "IV" (ARTICLE IV)
    section_title: str | None  # e.g. "Security Deposit"; None when the lease gives no title
    part: int  # 1-based; long clauses are split into several parts
    part_count: int
    page_start: int
    start_offset: int  # offset in page_start's text where the chunk begins
    page_end: int
    end_offset: int  # offset in page_end's text where the chunk ends (exclusive)
    text: str  # the chunk's lines joined by "\n", excluding repeated headers/footers

    @property
    def char_count(self) -> int:
        return len(self.text)
