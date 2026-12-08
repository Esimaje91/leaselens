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


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    page_number: int  # 1-based, matching what a reader sees in a PDF viewer
    text: str  # normalised; empty if the page has no extractable text
    image_count: int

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
