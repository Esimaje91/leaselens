"""Turn retrieved chunks into numbered sentences the model can cite by ID.

Each chunk becomes a numbered source, and each source a list of sentences with IDs like
``"2.3"`` (source 2, sentence 3). The model cites IDs only; our code looks the IDs up, so the
cited text shown to the user is always the lease's own text, never model output.

Every sentence also records where it is in the PDF (page and character offset at its start and
end), so a citation can be highlighted on the page.
"""

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

MAX_SENTENCE_CHARS = 400
# Longest lease (rendered numbered sentences, in characters) sent to the model whole. At ~3.2
# characters per token this is ~25k tokens: inside the default 32,768-token context, with room for
# the instructions and reply. Longer leases fall back to retrieved excerpts.
WHOLE_LEASE_MAX_CHARS = 80_000

# A sentence ends at . ; ? or ! followed by whitespace. Over-splitting (e.g. after "No.") only
# makes citations finer, so the rule stays simple, with one exception below.
_SENTENCE_END = re.compile(r"(?<=[.;?!])\s+")
# ...except after a list or clause marker ("7.", "a.", "(b).", "iv."): splitting there leaves a
# "sentence" that is only a marker ("The Tenant agrees to: a."), which reads as a defect.
# ...or after a common abbreviation: "Attachment No. 1" split at "No." produced the fragment
# "Attachment No.", which the model then reported as a blank in the lease (found by human labels,
# ADR 0010). "etc." can end a sentence; merging two sentences there only makes a citation longer.
_ABBREVIATION_BEFORE = re.compile(
    r"\b(?:No|Nos|Inc|Ltd|Co|Corp|Sec|Secs|Para|Art|Ch|Vol|St|Ave|Rd|Blvd|Apt|Bldg|Dept|Mr|Mrs|"
    r"Ms|Dr|Jr|Sr|vs|etc|approx|e\.g|i\.e|a\.m|p\.m|U\.S|U\.S\.C|C\.F\.R|CFR)\.$",
    re.IGNORECASE,
)
_LIST_MARKER_BEFORE = re.compile(r"(?:^|[\s(:])\(?(?:\d{1,2}|[A-Za-z]|[ivxIVX]{2,4})(?:\)\.?|\.)$")


class ChunkLike(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def chunk_index(self) -> int: ...
    @property
    def section_number(self) -> str | None: ...
    @property
    def section_title(self) -> str | None: ...
    @property
    def part(self) -> int: ...
    @property
    def part_count(self) -> int: ...
    @property
    def page_start(self) -> int: ...
    @property
    def start_offset(self) -> int: ...
    @property
    def page_end(self) -> int: ...
    @property
    def text(self) -> str: ...


@dataclass(frozen=True, slots=True)
class PagePosition:
    page: int
    offset: int  # character offset in that page's text


@dataclass(frozen=True, slots=True)
class Sentence:
    id: str  # "source.sentence", both 1-based
    text: str
    chunk_id: uuid.UUID
    start: PagePosition
    end: PagePosition  # exclusive


@dataclass(frozen=True, slots=True)
class Source:
    number: int
    chunk: ChunkLike
    sentences: tuple[Sentence, ...]

    @property
    def heading(self) -> str:
        chunk = self.chunk
        label = f"Section {chunk.section_number}" if chunk.section_number else "Lease text"
        title = f": {chunk.section_title}" if chunk.section_title else ""
        pages = (
            f"page {chunk.page_start}"
            if chunk.page_start == chunk.page_end
            else f"pages {chunk.page_start}-{chunk.page_end}"
        )
        part = f", part {chunk.part} of {chunk.part_count}" if chunk.part_count > 1 else ""
        return f"{label}{title} ({pages}{part})"


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Character spans of the sentences of ``text``. Over-long sentences are split further at
    line breaks, then hard-wrapped, so every citable unit stays short."""
    spans: list[tuple[int, int]] = []
    position = 0
    boundaries = [
        m
        for m in _SENTENCE_END.finditer(text)
        if not _LIST_MARKER_BEFORE.search(text[: m.start()])
        and not _ABBREVIATION_BEFORE.search(text[max(0, m.start() - 12) : m.start()])
    ]
    for match in [*boundaries, None]:
        end = match.start() if match else len(text)
        spans.extend(_limit_length(text, position, end))
        position = match.end() if match else len(text)
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _limit_length(text: str, start: int, end: int) -> list[tuple[int, int]]:
    if end - start <= MAX_SENTENCE_CHARS:
        return [(start, end)]
    newline = text.rfind("\n", start + 1, start + MAX_SENTENCE_CHARS)
    cut = newline if newline > start else start + MAX_SENTENCE_CHARS
    rest = cut + 1 if newline > start else cut
    return [(start, cut), *_limit_length(text, rest, end)]


def line_positions(
    chunk: ChunkLike, page_texts: Mapping[int, str]
) -> list[tuple[int, PagePosition]]:
    """For each line of the chunk text: (offset in chunk text, position in its page).

    A chunk's text is the page lines in its range minus repeated headers/footers, joined by
    newlines (ADR 0004). Walking both in order, skipping page lines that aren't the next chunk
    line, recovers each line's page position. Raises ValueError if the chunk doesn't match its
    pages, which would mean the stored data is inconsistent.
    """
    candidates: list[tuple[str, PagePosition]] = []
    for page in range(chunk.page_start, chunk.page_end + 1):
        offset = 0
        for line in page_texts[page].split("\n"):
            if page > chunk.page_start or offset >= chunk.start_offset:
                candidates.append((line, PagePosition(page, offset)))
            offset += len(line) + 1

    positions: list[tuple[int, PagePosition]] = []
    chunk_offset, cursor = 0, 0
    for line in chunk.text.split("\n"):
        while cursor < len(candidates) and candidates[cursor][0] != line:
            cursor += 1
        if cursor == len(candidates):
            raise ValueError(f"Chunk {chunk.id} does not match the text of its pages.")
        positions.append((chunk_offset, candidates[cursor][1]))
        chunk_offset += len(line) + 1
        cursor += 1
    return positions


def _to_page(lines: list[tuple[int, PagePosition]], chunk_offset: int) -> PagePosition:
    line_start, position = lines[0]
    for start, candidate in lines:
        if start > chunk_offset:
            break
        line_start, position = start, candidate
    return PagePosition(position.page, position.offset + chunk_offset - line_start)


def build_sources(chunks: Sequence[ChunkLike], page_texts: Mapping[int, str]) -> list[Source]:
    sources = []
    for number, chunk in enumerate(chunks, start=1):
        lines = line_positions(chunk, page_texts)
        sentences = tuple(
            Sentence(
                id=f"{number}.{index}",
                text=chunk.text[start:end],
                chunk_id=chunk.id,
                start=_to_page(lines, start),
                end=_to_page(lines, end),
            )
            for index, (start, end) in enumerate(split_sentences(chunk.text), start=1)
        )
        sources.append(Source(number=number, chunk=chunk, sentences=sentences))
    return sources


def render_sources(sources: Sequence[Source]) -> str:
    """The sources as the model sees them: a heading per source, one ID-tagged sentence per line."""
    blocks = []
    for source in sources:
        body = "\n".join(f"[{s.id}] {' '.join(s.text.split())}" for s in source.sentences)
        blocks.append(f'<source id="{source.number}" title="{source.heading}">\n{body}\n</source>')
    return "\n\n".join(blocks)
