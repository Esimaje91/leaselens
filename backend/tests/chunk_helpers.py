"""Helpers for chunking tests: build pages line by line, and check chunk provenance."""

from collections.abc import Sequence
from dataclasses import dataclass

from leaselens.ingestion.chunking import ChunkingConfig, find_page_furniture
from leaselens.ingestion.models import Chunk, ExtractedPage, TextLine

PAGE_HEIGHT = 800.0
BODY_TOP = 120.0
LINE_STEP = 14.0


@dataclass(frozen=True)
class Spec:
    text: str
    bold: bool = False
    x0: float = 72.0
    bold_prefix: str = ""
    y0: float | None = None  # None: placed in the body, below the previous body line


def header(text: str) -> Spec:
    return Spec(text, y0=20.0)


def footer(text: str) -> Spec:
    return Spec(text, y0=770.0)


def page(number: int, *specs: Spec | str) -> ExtractedPage:
    lines: list[TextLine] = []
    offset = 0
    body_y = BODY_TOP
    for item in specs:
        spec = item if isinstance(item, Spec) else Spec(item)
        if spec.y0 is None:
            y0, body_y = body_y, body_y + LINE_STEP
        else:
            y0 = spec.y0
        lines.append(
            TextLine(
                text=spec.text,
                start=offset,
                bold=spec.bold,
                bold_prefix=spec.bold_prefix,
                font_size=11.0,
                x0=spec.x0,
                y0=y0,
                y1=y0 + 11.0,
            )
        )
        offset += len(spec.text) + 1
    return ExtractedPage(
        page_number=number,
        text="\n".join(line.text for line in lines),
        image_count=0,
        lines=tuple(lines),
        height=PAGE_HEIGHT,
    )


def assert_provenance(
    pages: Sequence[ExtractedPage], chunks: Sequence[Chunk], config: ChunkingConfig | None = None
) -> None:
    """Every chunk's text must equal the page lines between its start and end positions, minus
    headers/footers. This is the guarantee citations rely on."""
    furniture = find_page_furniture(pages, config or ChunkingConfig())
    by_number = {p.page_number: p for p in pages}
    for chunk in chunks:
        expected: list[str] = []
        for number in range(chunk.page_start, chunk.page_end + 1):
            for line in by_number[number].lines:
                after_start = number > chunk.page_start or line.start >= chunk.start_offset
                before_end = number < chunk.page_end or line.end <= chunk.end_offset
                if after_start and before_end and (number, line.start) not in furniture:
                    expected.append(line.text)
        assert chunk.text == "\n".join(expected), f"chunk {chunk.index} does not match its pages"

    assert [c.index for c in chunks] == list(range(len(chunks)))
