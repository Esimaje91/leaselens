"""Golden tests: chunking of real government model leases (see fixtures/leases/README.md).

The expected values are facts about the documents (their clause numbering and headings), checked by
reading the PDFs, not outputs copied from the chunker.
"""

from functools import cache
from pathlib import Path

import pytest

from chunk_helpers import assert_provenance
from leaselens.ingestion.chunking import chunk_document
from leaselens.ingestion.models import Chunk, ChunkKind, ExtractedDocument
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import extract_pdf_document

FIXTURES = Path(__file__).parent / "fixtures" / "leases"
LIMITS = UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500)

FTC = "ftc-sample-rental-agreement.pdf"
HUD_90105A = "hud-90105a-model-lease.pdf"
HUD_92236 = "georgia-hud-92236-fillable.pdf"


@cache
def _load(name: str) -> tuple[ExtractedDocument, tuple[Chunk, ...]]:
    document = extract_pdf_document((FIXTURES / name).read_bytes(), filename=name, limits=LIMITS)
    return document, chunk_document(document.pages).chunks


def _clause_numbers(chunks: tuple[Chunk, ...]) -> list[str | None]:
    return [c.section_number for c in chunks if c.kind is ChunkKind.CLAUSE and c.part == 1]


def _titles(chunks: tuple[Chunk, ...]) -> dict[str | None, str | None]:
    return {c.section_number: c.section_title for c in chunks if c.kind is ChunkKind.CLAUSE}


def _clause_text(chunks: tuple[Chunk, ...], number: str) -> str:
    return "\n".join(c.text for c in chunks if c.section_number == number)


@pytest.mark.parametrize("name", [FTC, HUD_90105A, HUD_92236])
def test_chunks_are_well_formed(name: str) -> None:
    document, chunks = _load(name)

    assert_provenance(document.pages, chunks)
    assert all(c.char_count <= 2000 for c in chunks)
    assert chunks[0].kind is ChunkKind.PREAMBLE
    for chunk in chunks:
        assert 1 <= chunk.part <= chunk.part_count


def test_ftc_clauses_and_titles() -> None:
    _, chunks = _load(FTC)

    assert _clause_numbers(chunks) == [str(n) for n in range(1, 15)]
    titles = _titles(chunks)
    # Number and title sit on separate lines in this PDF ("1." then "FIXED-TERM AGREEMENT ...").
    assert titles["1"] == "FIXED-TERM AGREEMENT (LEASE)"
    assert titles["2"] == "RENT"
    assert titles["7"] == "SECURITY DEPOSIT"
    assert titles["14"] == "FULL DISCLOSURE"
    assert "SAMPLE RENTAL AGREEMENT" in chunks[0].text
    assert not any("Teacher Resources" in c.text for c in chunks)  # repeated page header


def test_hud_90105a_clauses_and_titles() -> None:
    _, chunks = _load(HUD_90105A)

    assert _clause_numbers(chunks) == [str(n) for n in range(1, 45)]
    titles = _titles(chunks)
    assert titles["7"] == "Security Deposit"
    assert titles["13"] == "Charges for Late Payments and Returned Checks"
    assert titles["44"] == "Signatures"
    assert "Model Lease for Subsidized Programs" in chunks[0].text
    assert not any("OMB Control No" in c.text for c in chunks[1:])  # header on 20 of 21 pages


def test_hud_92236_numbering_quirks() -> None:
    _, chunks = _load(HUD_92236)

    # The form genuinely has no clause 14; 18 and 25 are indented differently from the rest.
    assert _clause_numbers(chunks) == [str(n) for n in range(1, 27) if n != 14]
    # Clause 8(i) contains a nested list restarting at "1."; it must stay inside clause 8.
    assert "drug related criminal activity" in _clause_text(chunks, "8")
    assert _titles(chunks)["18"] == "Reasonable Accommodations"
    assert not any("Page 3 of 9" in c.text for c in chunks)


FILLED = Path(__file__).parent / "fixtures" / "leases" / "generated"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "hud-92236-filled-a.pdf",
            {
                None: ["Example Property Management LLC", "Jordan Rivera"],
                "1": ["1450 Maple Avenue", "Springfield, Illinois 62704", "April"],
                "2": ["1,150.00"],
                "4": ["850.00", "300.00"],
                "6": ["300.00"],
            },
        ),
        (
            "hud-92236-filled-b.pdf",
            {
                None: ["Sample Housing Partners Inc.", "Alex Morgan"],
                "1": ["22 Harbor Street", "Portland, Oregon 97205", "July"],
                "2": ["980.00"],
                "3": ["ALL"],
                "4": ["640.00", "340.00"],
            },
        ),
    ],
)
def test_filled_form_values_land_in_their_clauses(
    name: str, expected: dict[str | None, list[str]]
) -> None:
    document = extract_pdf_document((FILLED / name).read_bytes(), filename=name, limits=LIMITS)
    chunks = chunk_document(document.pages).chunks

    assert _clause_numbers(chunks) == [str(n) for n in range(1, 27) if n != 14]
    for section, values in expected.items():
        text = " ".join(" ".join(c.text.split()) for c in chunks if c.section_number == section)
        for value in values:
            assert value in text, f"{value!r} not in clause {section}"
