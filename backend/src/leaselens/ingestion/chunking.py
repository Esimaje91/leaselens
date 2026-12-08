"""Structure-aware chunking: split a lease into clause-sized chunks with exact provenance.

Pipeline:
1. **Page furniture.** Lines in the top or bottom band of the page whose text repeats on at least
   half the pages (digits ignored, so "Page 3 of 9" matches "Page 4 of 9") are headers or footers.
   They are left out of chunks; the stored page text is untouched.
2. **Clause boundaries.** A line starts a new top-level clause only if it has a clause marker
   ("13.", "SECTION 2", "ARTICLE IV") **and** fits the sequence: the first clause is 1, and each
   next clause is the previous number + 1 in the same marker style. A gap of one number (+ 2) is
   tolerated only when the line also aligns with clause 1's indentation, because real forms do
   skip numbers (HUD-92236 has no clause 14) but nested lists must not be mistaken for clauses.
   Numbering alone is not enough: leases nest numbered lists inside clauses, restarting at "1.".
   Indentation alone is not enough either: some forms indent individual clauses inconsistently.
3. **Titles.** Taken from the marker line (bold text, or an ALL-CAPS lead-in like "RENT.") or, when
   the marker stands alone ("1."), from the next line if it looks like a heading.
4. **Size.** Clauses over ``max_chars`` are split at sub-item boundaries ("(a)", "4.2"), falling
   back to line boundaries. Every part keeps the clause's number and title. Parts don't overlap: the
   number and title carry the context instead, and the citations stay unambiguous.

Text before clause 1 becomes a PREAMBLE chunk. If no clause structure is found, the whole text is
split by size into TEXT chunks, and a warning says so.
"""

import math
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from leaselens.ingestion.models import (
    Chunk,
    ChunkKind,
    ExtractedPage,
    ExtractionWarning,
    TextLine,
    WarningCode,
)

CHUNKER_VERSION = "clause-v1"


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    max_chars: int = 2000
    furniture_zone: float = 0.12  # top/bottom fraction of the page searched for headers/footers
    furniture_min_page_fraction: float = 0.5
    marker_indent_tolerance: float = 24.0  # points; used only to accept a skipped number
    # Indentation differences smaller than this (points) are layout noise, not structure.
    indent_resolution: float = 6.0
    max_title_chars: int = 80  # headings are short; longer bold lines are sentences
    max_title_words: int = 12


@dataclass(frozen=True, slots=True)
class ChunkingResult:
    chunks: tuple[Chunk, ...]
    warnings: tuple[ExtractionWarning, ...]


def chunk_document(
    pages: Sequence[ExtractedPage], config: ChunkingConfig | None = None
) -> ChunkingResult:
    config = config or ChunkingConfig()
    body = _body_lines(pages, config)
    sections = _split_into_sections(body, config)

    if not any(section.kind is ChunkKind.CLAUSE for section in sections):
        sections = [_Section(kind=ChunkKind.TEXT, lines=body)] if body else []
        warnings: tuple[ExtractionWarning, ...] = (
            (
                ExtractionWarning(
                    code=WarningCode.NO_CLAUSE_STRUCTURE,
                    message=(
                        "No numbered clauses were detected, so the text was split by size. "
                        "Chunks have no clause numbers or titles."
                    ),
                ),
            )
            if body
            else ()
        )
    else:
        warnings = ()

    chunks: list[Chunk] = []
    for section in sections:
        parts = _split_section(section.lines, config.max_chars)
        for part_number, part in enumerate(parts, start=1):
            chunks.append(
                Chunk(
                    index=len(chunks),
                    kind=section.kind,
                    section_number=section.number,
                    section_title=section.title,
                    part=part_number,
                    part_count=len(parts),
                    page_start=part[0].page_number,
                    start_offset=part[0].line.start,
                    page_end=part[-1].page_number,
                    end_offset=part[-1].line.end,
                    text="\n".join(item.line.text for item in part),
                )
            )
    return ChunkingResult(chunks=tuple(chunks), warnings=warnings)


# --- 1. Page furniture (headers and footers) ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _BodyLine:
    page_number: int
    line: TextLine


def find_page_furniture(
    pages: Sequence[ExtractedPage], config: ChunkingConfig
) -> set[tuple[int, int]]:
    """Return (page_number, line.start) for every header/footer line."""
    if len(pages) < 2:
        return set()

    pages_by_key: defaultdict[str, set[int]] = defaultdict(set)
    candidates: list[tuple[int, TextLine, str]] = []
    for page in pages:
        if page.height <= 0:
            continue
        top = page.height * config.furniture_zone
        bottom = page.height * (1 - config.furniture_zone)
        for line in page.lines:
            if line.y1 <= top or line.y0 >= bottom:
                key = _furniture_key(line.text)
                pages_by_key[key].add(page.page_number)
                candidates.append((page.page_number, line, key))

    threshold = max(2, math.ceil(config.furniture_min_page_fraction * len(pages)))
    return {
        (page_number, line.start)
        for page_number, line, key in candidates
        if len(pages_by_key[key]) >= threshold
    }


def _furniture_key(text: str) -> str:
    return re.sub(r"\d+", "#", text.casefold()).strip()


def _body_lines(pages: Sequence[ExtractedPage], config: ChunkingConfig) -> list[_BodyLine]:
    furniture = find_page_furniture(pages, config)
    return [
        _BodyLine(page.page_number, line)
        for page in pages
        for line in page.lines
        if (page.page_number, line.start) not in furniture
    ]


# --- 2 & 3. Clause boundaries and titles --------------------------------------------------------

_SECTION_MARKER = re.compile(
    r"^(?P<word>SECTION|Section|ARTICLE|Article|§)\s*(?P<num>\d{1,3}|[IVXLC]{1,7})\b[.:)]?\s*(?P<rest>.*)$"
)
_NUMERIC_MARKER = re.compile(r"^(?P<num>\d{1,3})[.)](?!\d)\s*(?P<rest>.*)$")
# Sub-item starts used as preferred split points inside a long clause.
_SUBITEM = re.compile(r"^(?:\(?[a-z]{1,4}\)|\(\d{1,3}\)|\d{1,3}\.\d{1,3}\.?|\d{1,3}[.)])(?=\s|$)")
_CAPS_LEAD_IN = re.compile(r"^(?P<title>[A-Z][A-Z0-9 ,&'/()\-]{2,80}?)\s*[.:](?:\s|$)")
# A short mixed-case lead-in ending in a colon: "Reasonable Accommodations: The LANDLORD ..."
_COLON_LEAD_IN = re.compile(r"^(?P<title>[A-Z][^:.;]{2,60}):(?:\s|$)")
_MAX_COLON_TITLE_WORDS = 6
# Headings are noun phrases ("Tenant Income Verification"); text before a colon that starts like a
# sentence ("The Landlord may terminate for:") introduces a list instead.
_SENTENCE_OPENERS = frozenset(
    {"the", "a", "an", "this", "that", "these", "if", "in", "each", "all", "any", "no", "when"}
)


def _is_label(text: str) -> bool:
    words = text.split()
    return len(words) <= _MAX_COLON_TITLE_WORDS and words[0].casefold() not in _SENTENCE_OPENERS


# A Title-Case lead-in ending in a period, then a new sentence: "4. Security Deposit. Tenant ..."
_PERIOD_LEAD_IN = re.compile(r"^(?P<title>[A-Z][^.:;]{1,60})\.\s+[A-Z(\"']")
_MINOR_WORDS = frozenset(
    {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to"}
)


def _is_title_case_label(text: str) -> bool:
    """'Security Deposit', 'Use of Premises': every word capitalised except minor words.
    A sentence like 'Rent is due monthly' fails because of 'is'/'due'."""
    words = text.split()
    return _is_label(text) and all(
        word[0].isupper() or not word[0].isalpha() or word.casefold() in _MINOR_WORDS
        for word in words
    )


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


@dataclass(frozen=True, slots=True)
class _Marker:
    style: str  # "numeric", "section", "article"
    number: int
    label: str  # as written: "13", "2", "IV"
    rest: str  # text after the marker on the same line


@dataclass(slots=True)
class _Section:
    kind: ChunkKind
    number: str | None = None
    title: str | None = None
    lines: list[_BodyLine] = field(default_factory=list)


def parse_marker(text: str) -> _Marker | None:
    if match := _SECTION_MARKER.match(text):
        word = match["word"].casefold()
        style = "article" if word == "article" else "section"
        label = match["num"]
        number = int(label) if label.isdigit() else _roman_to_int(label)
        return _Marker(style=style, number=number, label=label, rest=match["rest"].strip())
    if match := _NUMERIC_MARKER.match(text):
        label = match["num"]
        return _Marker(style="numeric", number=int(label), label=label, rest=match["rest"].strip())
    return None


def _roman_to_int(numeral: str) -> int:
    total = 0
    for i, char in enumerate(numeral):
        value = _ROMAN[char]
        following = _ROMAN[numeral[i + 1]] if i + 1 < len(numeral) else 0
        total += -value if value < following else value
    return total


class _Numbering:
    """Tracks the clause sequence, and any nested numbered list inside the current clause.

    A nested list restarts at "1." inside a clause. Without tracking it, the nested item that
    happens to equal the next clause number ("2." inside clause 1) would start a false clause.
    """

    def __init__(self, config: ChunkingConfig) -> None:
        self._config = config
        self._anchor: _Marker | None = None  # clause 1's marker: fixes the style
        self._anchor_x0 = 0.0
        self._previous = 0
        self._nested_next: int | None = None  # next expected number of the nested list, if any
        self._nested_x0 = 0.0

    def is_next_clause(self, marker: _Marker, line: TextLine) -> bool:
        """Decide whether ``marker`` starts the next top-level clause, updating the state."""
        if self._is_clause(marker, line):
            if self._anchor is None:
                self._anchor, self._anchor_x0 = marker, line.x0
            self._previous = marker.number
            self._nested_next = None
            return True
        self._track_nested(marker, line)
        return False

    def _is_clause(self, marker: _Marker, line: TextLine) -> bool:
        if self._anchor is None:
            return marker.number == 1
        if marker.style != self._anchor.style:
            return False
        if marker.number == self._previous + 1:
            return not self._continues_nested_list(marker, line)
        aligned = abs(line.x0 - self._anchor_x0) <= self._config.marker_indent_tolerance
        return marker.number == self._previous + 2 and aligned

    def _continues_nested_list(self, marker: _Marker, line: TextLine) -> bool:
        """Ambiguous case: the number continues both sequences. Indentation decides; a tie goes to
        the clause, since forms sometimes indent clauses inconsistently."""
        if self._nested_next != marker.number:
            return False
        nested_distance = abs(line.x0 - self._nested_x0)
        clause_distance = abs(line.x0 - self._anchor_x0)
        return nested_distance + self._config.indent_resolution < clause_distance

    def _track_nested(self, marker: _Marker, line: TextLine) -> None:
        if self._anchor is None or marker.style != "numeric":
            return
        if marker.number == 1:
            self._nested_next, self._nested_x0 = 2, line.x0
        elif self._nested_next == marker.number:
            self._nested_next += 1


def _split_into_sections(body: list[_BodyLine], config: ChunkingConfig) -> list[_Section]:
    sections = [_Section(kind=ChunkKind.PREAMBLE)]
    numbering = _Numbering(config)

    i = 0
    while i < len(body):
        item = body[i]
        marker = parse_marker(item.line.text)
        if marker and numbering.is_next_clause(marker, item.line):
            following = body[i + 1] if i + 1 < len(body) else None
            title, title_on_next_line = _clause_title(marker, item, following, config)
            section = _Section(
                kind=ChunkKind.CLAUSE, number=marker.label, title=title, lines=[item]
            )
            if title_on_next_line and following is not None:
                section.lines.append(following)
                i += 1
            sections.append(section)
        else:
            sections[-1].lines.append(item)
        i += 1

    return [section for section in sections if section.lines]


def _clause_title(
    marker: _Marker, item: _BodyLine, following: _BodyLine | None, config: ChunkingConfig
) -> tuple[str | None, bool]:
    """Return (title, whether the title is the following line)."""
    line = item.line
    if not marker.rest:
        if (
            following is not None
            and following.page_number == item.page_number
            and _looks_like_heading(following.line, config)
        ):
            return _clean_title(following.line.text, config), True
        return None, False

    if line.bold and _is_short_heading(marker.rest, config):
        return _clean_title(marker.rest, config), False

    # A bold lead-in followed by plain text: "4. Security Deposit. Tenant shall pay ..."
    if line.bold_prefix and len(line.bold_prefix) < len(line.text):
        prefix_marker = parse_marker(line.bold_prefix)
        bold_rest = prefix_marker.rest if prefix_marker else ""
        if bold_rest:
            return _clean_title(bold_rest, config), False

    if match := _CAPS_LEAD_IN.match(marker.rest):
        return _clean_title(match["title"], config), False
    match = _COLON_LEAD_IN.match(marker.rest)
    if match and _is_label(match["title"]):
        return _clean_title(match["title"], config), False
    match = _PERIOD_LEAD_IN.match(marker.rest)
    if match and _is_title_case_label(match["title"]):
        return _clean_title(match["title"], config), False
    return None, False


def _is_short_heading(text: str, config: ChunkingConfig) -> bool:
    return len(text) <= config.max_title_chars and len(text.split()) <= config.max_title_words


def _looks_like_heading(line: TextLine, config: ChunkingConfig) -> bool:
    if not _is_short_heading(line.text, config) or _SUBITEM.match(line.text):
        return False
    has_letters = any(char.isalpha() for char in line.text)
    return line.bold or (has_letters and line.text == line.text.upper())


def _clean_title(text: str, config: ChunkingConfig) -> str | None:
    title = text.strip().rstrip(":.").strip()
    return title[: config.max_title_chars] or None


# --- 4. Size limits ----------------------------------------------------------------------------


def _split_section(lines: list[_BodyLine], max_chars: int) -> list[list[_BodyLine]]:
    """Split a section into parts of at most ``max_chars`` (a single over-long line is kept whole).

    Prefers sub-item boundaries; falls back to line boundaries inside an over-long sub-item.
    """
    if _joined_length(lines) <= max_chars:
        return [lines]

    blocks: list[list[_BodyLine]] = [[]]
    for position, item in enumerate(lines):
        # Position 0 is the clause's own marker line, which also looks like a sub-item.
        if position > 0 and _SUBITEM.match(item.line.text) and blocks[-1]:
            blocks.append([])
        blocks[-1].append(item)

    units: list[list[_BodyLine]] = []
    for block in blocks:
        if _joined_length(block) <= max_chars:
            units.append(block)
        else:
            units.extend([item] for item in block)

    parts: list[list[_BodyLine]] = [[]]
    for unit in units:
        if parts[-1] and _joined_length(parts[-1] + unit) > max_chars:
            parts.append([])
        parts[-1].extend(unit)
    return parts


def _joined_length(lines: Sequence[_BodyLine]) -> int:
    return sum(len(item.line.text) for item in lines) + max(len(lines) - 1, 0)
