"""Answer quality with a real local language model on the real fixture leases.

Opt-in: `uv run pytest -m llm -s` (needs the Ollama app running and the model downloaded).
Choose models with LEASELENS_EVAL_LLM_MODELS="qwen3.5:9b,gpt-oss:20b" and thinking with
LEASELENS_EVAL_LLM_THINK=true.

Questions and expected clauses were fixed before running (clause titles; see ADR 0006). The
"absent" questions were checked to have no matching words in the lease text at all. Pass criteria,
also fixed in advance: >= 18/24 positive questions cite the expected clause, and >= 4/6 absent
questions are answered "not_in_lease".
"""

import os
import time
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from leaselens.ingestion.validation import UploadLimits
from leaselens.llm.ollama_model import OllamaChatModel
from leaselens.qa.grounding import AnswerStatus
from leaselens.retrieval.embeddings import FastEmbedEmbedder
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.services.question_service import QuestionService
from leaselens.services.search_service import SearchService
from leaselens.storage.file_store import LocalFileStore
from test_model_retrieval import CASES, FIXTURES, MODEL_CACHE, F, G, H

pytestmark = pytest.mark.llm

LIMITS = UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500)
MODELS = os.environ.get("LEASELENS_EVAL_LLM_MODELS", "qwen3.5:9b").split(",")
THINK = os.environ.get("LEASELENS_EVAL_LLM_THINK", "false").lower() == "true"

ABSENT = [
    (H, "Is smoking allowed in the apartment?"),
    (H, "Is there a swimming pool I can use?"),
    (F, "Who is responsible for snow removal?"),
    (F, "Is internet included in the rent?"),
    (G, "Can I use a barbecue grill on the balcony?"),
    (G, "Is there a gym in the building?"),
]


@pytest.fixture(scope="module")
def embedder() -> FastEmbedEmbedder:
    return FastEmbedEmbedder("BAAI/bge-small-en-v1.5", cache_dir=MODEL_CACHE)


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
    return {
        name: service.ingest(
            (FIXTURES / name).read_bytes(), filename=name, limits=LIMITS
        ).document.id
        for name in (F, H, G)
    }


@pytest.mark.parametrize("model_name", MODELS)
def test_answers_cite_the_right_clause_and_admit_gaps(
    session: Session, embedder: FastEmbedEmbedder, leases: dict[str, uuid.UUID], model_name: str
) -> None:
    model = OllamaChatModel(model_name, think=THINK, num_ctx=16384)
    service = QuestionService(session, SearchService(session, embedder=embedder), model, top_k=8)

    correct, failures, seconds, unverified, invalid = 0, [], [], 0, 0
    for lease, question, expected in CASES:
        started = time.perf_counter()
        result = service.ask(leases[lease], question)
        seconds.append(time.perf_counter() - started)
        cited = {
            chunk.section_number
            for statement in result.answer.statements
            for sentence in statement.citations
            for chunk in [next(s.chunk for s in result.sources if s.chunk.id == sentence.chunk_id)]
        }
        unverified += sum(1 for s in result.answer.statements if not s.verified)
        invalid += result.answer.invalid_citations
        ok = result.answer.status is not AnswerStatus.NOT_IN_LEASE and bool(expected & cited)
        correct += ok
        if not ok:
            failures.append(f"{question!r}: {result.answer.status}, cited {sorted(cited, key=str)}")

    admitted, absent_failures = 0, []
    for lease, question in ABSENT:
        started = time.perf_counter()
        result = service.ask(leases[lease], question)
        seconds.append(time.perf_counter() - started)
        ok = result.answer.status is AnswerStatus.NOT_IN_LEASE
        admitted += ok
        if not ok:
            absent_failures.append(f"{question!r}: {result.answer.status}")

    seconds.sort()
    print(
        f"\n{model_name} think={THINK}: cited expected clause {correct}/{len(CASES)}, "
        f"admitted gaps {admitted}/{len(ABSENT)}, unverified statements {unverified}, "
        f"invalid IDs {invalid}, median {seconds[len(seconds) // 2]:.1f}s, max {seconds[-1]:.1f}s"
    )
    for line in failures + absent_failures:
        print("   miss:", line)
    assert correct >= 18
    assert admitted >= 4
