"""Lease analysis with a real local model on the three fixture leases.

Opt-in: `uv run pytest -m llm -s -k analysis` (Ollama running; about 4 minutes per lease).

The answer key (evals/datasets/analysis.toml) was written from the lease texts before the analyser
was first run: for each field, the statuses that are correct and the clauses that cover it. The
FTC sample is filled in; HUD-90105-A and HUD-92236 are blank templates, so most amounts are blanks.

Pass criteria, fixed in advance (ADR 0008):
1. >= 80% of the 39 fields: correct status, citing an expected clause (unless correctly absent).
2. No invented figures on fields the form leaves blank.
3. No legal conclusions in the output (also enforced by code).
4. Every flag cites lease text (also enforced by code).
5. Under 5 minutes per lease.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from leaselens.analysis.analyser import LeaseAnalyser
from leaselens.analysis.checks import legal_conclusion
from leaselens.analysis.schema import AnalysisResult
from leaselens.db.repositories import DocumentRepository
from leaselens.evals.dataset import load_analysis_dataset
from leaselens.ingestion.validation import UploadLimits
from leaselens.llm.ollama_model import OllamaChatModel
from leaselens.retrieval.embeddings import FastEmbedEmbedder
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.services.search_service import SearchService
from leaselens.storage.file_store import LocalFileStore
from test_model_retrieval import FIXTURES, MODEL_CACHE, F, G, H

pytestmark = pytest.mark.llm

LIMITS = UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500)
DATASETS = Path(__file__).resolve().parents[1] / "evals" / "datasets"
_DATA = load_analysis_dataset(
    DATASETS / "analysis.toml",
    [DATASETS / "qa.toml", DATASETS / "user_questions.toml"],
    Path(__file__).resolve().parents[1],
)
_FILE_TO_KEY = {F: "ftc", H: "hud", G: "georgia"}

# The answer key lives in evals/datasets/analysis.toml (the single source of truth).
Key = dict[str, tuple[set[str], set[str | None]]]
ANSWER_KEY: dict[str, Key] = {
    file: {
        t.key: (set(t.statuses), {None if c == "preamble" else c for c in t.clauses})
        for t in _DATA.terms
        if t.lease == key
    }
    for file, key in _FILE_TO_KEY.items()
}
# Fields whose values the blank forms leave empty: any figure there would be invented.
BLANK_FIELDS = {
    H: {"parties", "property_address", "lease_term", "rent", "security_deposit"},
    G: {"parties", "property_address", "lease_term", "rent", "security_deposit", "utilities"},
}


@pytest.fixture(scope="module")
def session(db_engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=db_engine, expire_on_commit=False)() as module_session:
        yield module_session
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))


def _grade(lease: str, result: AnalysisResult) -> tuple[int, list[str], list[str]]:
    correct, misses, invented = 0, [], []
    for term in result.key_terms:
        statuses, clauses = ANSWER_KEY[lease][term.key]
        cited = {c.section_number for c in term.citations}
        ok = term.status in statuses and (not clauses or bool(cited & clauses))
        correct += ok
        if not ok:
            misses.append(f"{term.key}: {term.status}, cited {sorted(cited, key=str)}")
        if term.key in BLANK_FIELDS.get(lease, set()) and any(
            "figures not found" in n for n in term.notices
        ):
            invented.append(f"{term.key}: {term.summary}")
    return correct, misses, invented


def test_analysis_matches_the_answer_key(
    session: Session, tmp_path_factory: pytest.TempPathFactory
) -> None:
    embedder = FastEmbedEmbedder("BAAI/bge-small-en-v1.5", cache_dir=MODEL_CACHE)
    documents = DocumentService(
        session, LocalFileStore(tmp_path_factory.mktemp("u")), EmbeddingService(session, embedder)
    )
    analyser = LeaseAnalyser(
        SearchService(session, embedder=embedder), OllamaChatModel("qwen3.5:9b")
    )
    repository = DocumentRepository(session)

    total, all_invented, slowest = 0, [], 0.0
    for lease in (F, H, G):
        document_id: uuid.UUID = documents.ingest(
            (FIXTURES / lease).read_bytes(), filename=lease, limits=LIMITS
        ).document.id
        document = repository.get(document_id, with_pages=True)
        assert document is not None
        result = analyser.analyse(
            document_id,
            repository.list_chunks(document_id),
            {p.page_number: p.text for p in document.pages},
        )
        correct, misses, invented = _grade(lease, result)
        total += correct
        all_invented += invented
        slowest = max(slowest, result.usage.seconds)
        print(
            f"\n{lease}: {correct}/13 key terms correct, {len(result.flags)} flags, "
            f"{result.usage.llm_calls} calls, {result.usage.seconds:.0f} s"
        )
        for miss in misses:
            print("   miss:", miss)
        for term in result.key_terms:
            for notice in term.notices:
                print(f"   notice [{term.key}]: {notice}")
        for flag in result.flags:
            sections = sorted({c.section_number or "-" for c in flag.citations})
            print(f"   flag {flag.category} §{','.join(sections)}: {flag.topic}: {flag.quote!r}")
        texts = [t.summary for t in result.key_terms] + [
            f"{f.topic} {f.question_to_ask}" for f in result.flags
        ]
        assert not [t for t in texts if legal_conclusion(t)]
        assert all(flag.citations for flag in result.flags)

    print(f"\nTOTAL: {total}/39 key terms correct; invented figures: {all_invented}")
    assert total >= 32  # 80% of 39, rounded up
    assert all_invented == []
    assert slowest < 300
