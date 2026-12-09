"""Golden keyword-search tests on real government model leases.

Each expected clause was chosen from the lease's own clause titles before running the search; the
tests check that keyword search puts it first. Questions phrased in other words than the lease's
(e.g. "Can my landlord keep my deposit for cleaning?") are known keyword-search failures, recorded
in docs/adr/0005-keyword-retrieval.md; they are the target of semantic search in Phase 3B.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import DocumentService
from leaselens.services.search_service import SearchService
from leaselens.storage.file_store import LocalFileStore

FIXTURES = Path(__file__).parent / "fixtures" / "leases"
LIMITS = UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500)

FTC = "ftc-sample-rental-agreement.pdf"
HUD_90105A = "hud-90105a-model-lease.pdf"
HUD_92236 = "georgia-hud-92236-fillable.pdf"


@pytest.fixture(scope="module")
def session(db_engine: Engine, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Session]:
    """One session for the module, so each lease is ingested once."""
    with sessionmaker(bind=db_engine, expire_on_commit=False)() as module_session:
        yield module_session
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))


@pytest.fixture(scope="module")
def leases(session: Session, tmp_path_factory: pytest.TempPathFactory) -> dict[str, uuid.UUID]:
    service = DocumentService(session, LocalFileStore(tmp_path_factory.mktemp("uploads")))
    return {
        name: service.ingest(
            (FIXTURES / name).read_bytes(), filename=name, limits=LIMITS
        ).document.id
        for name in (FTC, HUD_90105A, HUD_92236)
    }


@pytest.mark.parametrize(
    ("lease", "query", "clause"),
    [
        (HUD_90105A, "late fee", "13"),  # Charges for Late Payments and Returned Checks
        (HUD_90105A, "returned check", "13"),
        (HUD_90105A, "security deposit", "7"),  # Security Deposit
        (HUD_90105A, "keys and locks", "18"),  # Keys and Locks
        (HUD_90105A, "pets", "25"),  # Pets
        (HUD_90105A, "eviction", "36"),  # Eviction
        (HUD_90105A, "Can the landlord enter my apartment?", "24"),  # Access by Landlord
        (FTC, "security deposit", "7"),  # SECURITY DEPOSIT
        (FTC, "pets", "13"),  # PETS
        (FTC, "returned check", "6"),  # BAD-CHECK SERVICING CHARGE
        (FTC, "when is rent due", "5"),  # RENT DUE DATE
        (HUD_92236, "reasonable accommodation", "18"),  # Reasonable Accommodations
    ],
)
def test_keyword_search_finds_the_clause_first(
    session: Session, leases: dict[str, uuid.UUID], lease: str, query: str, clause: str
) -> None:
    result = SearchService(session).search(leases[lease], query, top_k=5)

    assert result.hits, f"no results for {query!r}"
    assert result.hits[0].chunk.section_number == clause
