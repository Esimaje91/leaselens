"""Retrieval quality with the real local models on the real fixture leases.

Opt-in (`uv run pytest -m model -s`): downloads the models on first run (to backend/data/models)
and takes several seconds. The expected clauses were fixed from the leases' clause titles before
any search was run. The 12 "golden" questions use the lease's own words; the 12 "paraphrased"
ones use everyday words (see ADR 0006).
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from leaselens.ingestion.validation import UploadLimits
from leaselens.retrieval.embeddings import FastEmbedEmbedder
from leaselens.retrieval.rerank import FastEmbedReranker, Reranker
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.services.search_service import SearchMode, SearchService
from leaselens.storage.file_store import LocalFileStore

pytestmark = pytest.mark.model

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODEL_CACHE = BACKEND_DIR / "data" / "models"  # shared with the app, so models download once
FIXTURES = Path(__file__).parent / "fixtures" / "leases"
LIMITS = UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500)

H, F, G = (
    "hud-90105a-model-lease.pdf",
    "ftc-sample-rental-agreement.pdf",
    "georgia-hud-92236-fillable.pdf",
)
GOLDEN = [
    (H, "late fee", {"13"}),
    (H, "returned check", {"13"}),
    (H, "security deposit", {"7"}),
    (H, "keys and locks", {"18"}),
    (H, "pets", {"25"}),
    (H, "eviction", {"36"}),
    (H, "Can the landlord enter my apartment?", {"24"}),
    (F, "security deposit", {"7"}),
    (F, "pets", {"13"}),
    (F, "returned check", {"6"}),
    (F, "when is rent due", {"5"}),
    (G, "reasonable accommodation", {"18"}),
]
PARAPHRASED = [
    (F, "Can my landlord keep my deposit for cleaning?", {"7", "8"}),
    (H, "Can my landlord keep my deposit for cleaning?", {"7"}),
    (H, "Can I get my landlord to fix things that are broken?", {"19"}),
    (H, "Can I paint the walls?", {"20"}),
    (H, "Can my landlord come into my unit?", {"24"}),
    (H, "Can I have a dog?", {"25"}),
    (H, "How can the landlord end my lease?", {"31", "32"}),
    (F, "Can I have a cat?", {"13"}),
    (F, "What if my check bounces?", {"6"}),
    (F, "Who pays for electricity and water?", {"11"}),
    (F, "Can I keep my car in the garage?", {"10"}),
    (G, "Can I ask for changes because of a disability?", {"18"}),
]
CASES = GOLDEN + PARAPHRASED


@pytest.fixture(scope="module")
def embedder() -> FastEmbedEmbedder:
    return FastEmbedEmbedder("BAAI/bge-small-en-v1.5", cache_dir=MODEL_CACHE)


@pytest.fixture(scope="module")
def reranker() -> FastEmbedReranker:
    return FastEmbedReranker("Xenova/ms-marco-MiniLM-L-6-v2", cache_dir=MODEL_CACHE)


@pytest.fixture(scope="module")
def session(db_engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=db_engine, expire_on_commit=False)() as module_session:
        yield module_session
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))


@pytest.fixture(scope="module")
def leases(
    session: Session, embedder: FastEmbedEmbedder, tmp_path_factory: pytest.TempPathFactory
) -> dict[str, uuid.UUID]:
    service = DocumentService(
        session,
        LocalFileStore(tmp_path_factory.mktemp("uploads")),
        EmbeddingService(session, embedder),
    )
    ids = {}
    for name in (F, H, G):
        document = service.ingest((FIXTURES / name).read_bytes(), filename=name, limits=LIMITS)
        ids[name] = document.document.id
    assert set(service.embedding_statuses(list(ids.values())).values()) == {"complete"}
    return ids


def _top_clauses(
    session: Session,
    embedder: FastEmbedEmbedder,
    reranker: Reranker | None,
    document_id: uuid.UUID,
    query: str,
    mode: SearchMode,
) -> list[str | None]:
    service = SearchService(session, embedder=embedder, reranker=reranker)
    hits = service.search(document_id, query, top_k=10, mode=mode).hits
    return list(dict.fromkeys(h.chunk.section_number for h in hits))  # parts of a clause count once


def test_hybrid_is_at_least_as_good_as_either_retriever(
    session: Session,
    embedder: FastEmbedEmbedder,
    reranker: FastEmbedReranker,
    leases: dict[str, uuid.UUID],
) -> None:
    configs = {
        "keyword": (SearchMode.KEYWORD, None),
        "semantic": (SearchMode.SEMANTIC, None),
        "hybrid": (SearchMode.HYBRID, None),
        "hybrid+rerank": (SearchMode.HYBRID, reranker),
    }
    hit1: dict[str, list[bool]] = {name: [] for name in configs}
    hit3: dict[str, list[bool]] = {name: [] for name in configs}
    for lease, query, expected in CASES:
        for name, (mode, rr) in configs.items():
            top = _top_clauses(session, embedder, rr, leases[lease], query, mode)
            hit1[name].append(bool(top) and top[0] in expected)
            hit3[name].append(bool(expected & set(top[:3])))

    print(f"\n{'':14} {'golden@1':>9} {'para@1':>7} {'all@1':>6} {'all@3':>6}")
    for name in configs:
        g, p = sum(hit1[name][:12]), sum(hit1[name][12:])
        print(f"{name:14} {g:>6}/12 {p:>4}/12 {g + p:>3}/24 {sum(hit3[name]):>3}/24")

    total = {name: sum(values) for name, values in hit1.items()}
    assert total["hybrid"] >= total["keyword"]
    assert total["hybrid"] >= total["semantic"]
    # Fusion must not lose what keyword search gets right on the lease's own vocabulary.
    missed = [q for (_, q, _), ok in zip(GOLDEN, hit1["hybrid"][:12], strict=True) if not ok]
    assert not missed, missed
