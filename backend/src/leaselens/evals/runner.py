"""Run evaluation suites against the real services and models, producing a results document.

A results document is plain JSON: run metadata (git commit, dataset version, models, settings,
prompt versions), one record per question, and summary metrics with 95% intervals. Records keep the
model's statements and citations, so later analysis (e.g. faithfulness judging, Phase 5B) needs no
re-run.
"""

import hashlib
import logging
import re
import subprocess
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from leaselens.analysis.analyser import LeaseAnalyser
from leaselens.analysis.prompts import ANALYSIS_PROMPT_VERSION
from leaselens.core.config import Settings
from leaselens.db.models import Chunk
from leaselens.db.repositories import DocumentRepository
from leaselens.db.session import create_db_engine, create_session_factory
from leaselens.evals import metrics
from leaselens.evals.cache import CachingChatModel
from leaselens.evals.dataset import PREAMBLE, AnalysisDataset, Dataset, Question
from leaselens.evals.stats import bootstrap, mean
from leaselens.ingestion.validation import UploadLimits
from leaselens.llm.ollama_model import OllamaChatModel
from leaselens.qa.grounding import AnswerStatus, StatementKind
from leaselens.qa.prompts import QA_PROMPT_VERSION
from leaselens.qa.rewrite import REWRITE_PROMPT_VERSION, Exchange
from leaselens.retrieval.embeddings import Embedder, FastEmbedEmbedder
from leaselens.retrieval.rerank import FastEmbedReranker
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.services.question_service import QuestionAnswer, QuestionService, StatementReady
from leaselens.services.search_service import SearchMode, SearchService
from leaselens.storage.file_store import LocalFileStore

logger = logging.getLogger(__name__)

RETRIEVAL_MODES = ("keyword", "semantic", "hybrid", "hybrid+rerank")
RETRIEVAL_DEPTH = 10  # chunks retrieved per query; clause ranks are computed from these
KS = (1, 3, 5)


def clause_label(chunk: Chunk) -> str:
    return chunk.section_number or PREAMBLE


@dataclass
class Context:
    settings: Settings
    session: Session
    embedder: Embedder
    documents: dict[str, uuid.UUID]  # lease key -> document id


def open_context(settings: Settings, dataset: Dataset | AnalysisDataset) -> Context:
    """Connect to the configured database and make sure every dataset lease is stored and
    embedded (ingestion is idempotent, so existing documents are reused)."""
    session = create_session_factory(create_db_engine(settings.database_url.get_secret_value()))()
    embedder = FastEmbedEmbedder(settings.embedding_model, cache_dir=settings.model_cache_dir)
    service = DocumentService(
        session, LocalFileStore(settings.storage_dir), EmbeddingService(session, embedder)
    )
    limits = UploadLimits(max_bytes=settings.max_upload_bytes, max_pages=settings.max_pages)
    documents = {}
    for key, lease in dataset.leases.items():
        data = lease.file.read_bytes()
        result = service.ingest(data, filename=lease.file.name, limits=limits)
        documents[key] = result.document.id
    return Context(settings, session, embedder, documents)


def metadata(
    suite: str, split: str, dataset: Dataset | AnalysisDataset, config: dict[str, Any]
) -> dict[str, Any]:
    return {
        "suite": suite,
        "split": split,
        "dataset_version": dataset.version,
        "config": config,
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain")),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("git %s failed: %s", " ".join(args), exc)
        return "unknown"


# --- Retrieval -----------------------------------------------------------------------------------


def run_retrieval(ctx: Context, dataset: Dataset, split: str, modes: list[str]) -> dict[str, Any]:
    questions = [q for q in dataset.select(split) if q.answerable]
    reranker = FastEmbedReranker(
        ctx.settings.reranker_model, cache_dir=ctx.settings.model_cache_dir
    )
    services = {
        "keyword": (SearchService(ctx.session, embedder=ctx.embedder), SearchMode.KEYWORD),
        "semantic": (SearchService(ctx.session, embedder=ctx.embedder), SearchMode.SEMANTIC),
        "hybrid": (SearchService(ctx.session, embedder=ctx.embedder), SearchMode.HYBRID),
        "hybrid+rerank": (
            SearchService(ctx.session, embedder=ctx.embedder, reranker=reranker),
            SearchMode.HYBRID,
        ),
    }
    records = []
    for q in questions:
        record: dict[str, Any] = _question_fields(q)
        for mode in modes:
            service, search_mode = services[mode]
            started = time.perf_counter()
            result = service.search(
                ctx.documents[q.lease], q.question, top_k=RETRIEVAL_DEPTH, mode=search_mode
            )
            ranked = metrics.dedupe([clause_label(h.chunk) for h in result.hits])
            record[mode] = {"ranked": ranked, "ms": round((time.perf_counter() - started) * 1000)}
        records.append(record)
    summary = {mode: _retrieval_summary(records, mode) for mode in modes}
    return {"records": records, "summary": summary}


def retrieval_scores(record: dict[str, Any], mode: str) -> dict[str, float]:
    ranked, gold = record[mode]["ranked"], set(record["gold"])
    scores = {f"hit@{k}": metrics.hit_at(ranked, gold, k) for k in KS}
    scores |= {f"recall@{k}": metrics.recall_at(ranked, gold, k) for k in KS}
    scores["mrr"] = metrics.reciprocal_rank(ranked, gold)
    scores["ndcg@5"] = metrics.ndcg_at(ranked, gold, 5)
    return scores


def _retrieval_summary(records: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    per_item = [retrieval_scores(r, mode) for r in records]
    summary = (
        {name: _est(bootstrap([s[name] for s in per_item])) for name in per_item[0]}
        if per_item
        else {}
    )
    for style in ("lease_vocabulary", "paraphrase"):
        subset = [s for s, r in zip(per_item, records, strict=True) if r["style"] == style]
        summary[f"hit@3[{style}]"] = _est(bootstrap([s["hit@3"] for s in subset]))
    return summary


# --- Question answering ----------------------------------------------------------------------


def run_qa(
    ctx: Context,
    dataset: Dataset,
    split: str,
    *,
    model: str,
    context: str,
    top_k: int,
    think: bool,
    cache_dir: Path,
    limit: int | None = None,
    progress: Callable[[int, int], None] | None = None,
    context_questions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """``context_questions``: question id -> an earlier question. That question is asked first
    and its exchange passed as conversation context (follow-ups, or a context-robustness check)."""
    chat = CachingChatModel(
        OllamaChatModel(
            model,
            host=ctx.settings.ollama_host,
            num_ctx=ctx.settings.llm_num_ctx,
            think=think,
            timeout_seconds=ctx.settings.llm_timeout_seconds,
        ),
        cache_dir,
        options={"think": think, "num_ctx": ctx.settings.llm_num_ctx},
    )
    service = QuestionService(
        ctx.session,
        SearchService(ctx.session, embedder=ctx.embedder),
        chat,
        top_k=top_k,
        context=context,  # type: ignore[arg-type]  # validated by the CLI
    )
    questions = dataset.select(split)[:limit]
    records = []
    for index, q in enumerate(questions, start=1):
        previous: tuple[Exchange, ...] = ()
        first = (context_questions or {}).get(q.id)
        if first is not None:
            earlier = service.ask(ctx.documents[q.lease], first)
            previous = (Exchange(first, answer_text(earlier)),)
        started = time.perf_counter()
        result = service.ask(ctx.documents[q.lease], q.question, previous)
        chunk_label = {s.chunk.id: s.chunk.section_number or PREAMBLE for s in result.sources}
        statements: list[dict[str, Any]] = [
            {
                "text": s.text,
                "kind": s.kind.value,
                "verified": s.verified,
                "citations": [
                    {"id": c.id, "clause": chunk_label[c.chunk_id], "text": c.text}
                    for c in s.citations
                ],
            }
            for s in result.answer.statements
        ]
        records.append(
            _question_fields(q)
            | {
                "status": result.answer.status.value,
                "grounded": result.answer.grounded,
                "cited": sorted({c["clause"] for s in statements for c in s["citations"]}),
                "retrieved": metrics.dedupe(
                    [s.chunk.section_number or PREAMBLE for s in result.sources]
                ),
                "statements": statements,
                "invalid_citations": result.answer.invalid_citations,
                "first": first,
                "asked_as": result.asked_as,
                "notices": list(result.notices),
                "prompt_tokens": result.usage.prompt_tokens if result.usage else 0,
                "output_tokens": result.usage.output_tokens if result.usage else 0,
                "model_ms": result.usage.duration_ms if result.usage else 0,
                "cached": chat.last_was_cached if result.usage else False,
                "wall_ms": round((time.perf_counter() - started) * 1000),
            }
        )
        if progress:
            progress(index, len(questions))
    summary = qa_summary(records)
    if context_questions:
        summary["rewritten_rate"] = round(mean([1.0 if r["asked_as"] else 0.0 for r in records]), 3)
    return {
        "records": records,
        "summary": summary,
        "cache": {"hits": chat.hits, "misses": chat.misses},
        "prompt_version": QA_PROMPT_VERSION,
        "rewrite_prompt_version": REWRITE_PROMPT_VERSION,
    }


def run_streaming(
    ctx: Context,
    dataset: Dataset,
    split: str,
    *,
    model: str,
    limit: int | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """How long a reader waits: time to the first streamed statement versus the whole answer.
    Uncached on purpose (a cached reply has no timing); the model is warmed up first so the first
    question doesn't pay for loading it."""
    chat = OllamaChatModel(
        model,
        host=ctx.settings.ollama_host,
        num_ctx=ctx.settings.llm_num_ctx,
        timeout_seconds=ctx.settings.llm_timeout_seconds,
    )
    service = QuestionService(ctx.session, SearchService(ctx.session, embedder=ctx.embedder), chat)
    questions = [q for q in dataset.select(split) if q.answerable][:limit]
    if questions:
        service.ask(ctx.documents[questions[0].lease], "Warm-up: what is this document?")
    records: list[dict[str, Any]] = []
    for index, q in enumerate(questions, start=1):
        started = time.perf_counter()
        first_ms: int | None = None
        statements = 0
        for event in service.ask_stream(ctx.documents[q.lease], q.question):
            if isinstance(event, StatementReady):
                statements += 1
                if first_ms is None:
                    first_ms = round((time.perf_counter() - started) * 1000)
        total_ms = round((time.perf_counter() - started) * 1000)
        records.append(
            {
                "id": q.id,
                "first_statement_ms": first_ms,
                "total_ms": total_ms,
                "statements": statements,
            }
        )
        if progress:
            progress(index, len(questions))
    timed = [r for r in records if r["first_statement_ms"] is not None]
    firsts: list[int] = [r["first_statement_ms"] for r in timed]
    totals: list[int] = [r["total_ms"] for r in records]
    return {
        "records": records,
        "summary": {
            "first_statement_ms": _percentile_summary(firsts),
            "total_ms": _percentile_summary(totals),
            "share_of_wait_saved": round(1 - sum(firsts) / sum(r["total_ms"] for r in timed), 3)
            if timed
            else None,
        },
    }


def answer_text(result: QuestionAnswer) -> str:
    """An answer as the user read it: its statements' text, in order."""
    return " ".join(s.text for s in result.answer.statements)


def qa_scores(record: dict[str, Any]) -> dict[str, float]:
    """Per-question binary outcomes. Keys present depend on the question type.

    Scoring rule for ``partially`` questions (decided 2026-12-12, backlog item 10): the lease covers
    only part of the question, so "the lease doesn't fully address this" while citing the clause
    that covers the part it does is a good answer. For them, citing a gold clause counts whatever
    the stated status, and a false abstention means abstaining *without* citing anything.
    Answerable questions keep the stricter rule: the answer must not abstain and must cite gold.
    """
    abstained = record["status"] == AnswerStatus.NOT_IN_LEASE.value
    if record["type"] == "absent":
        return {"abstained_correctly": float(abstained)}
    cited_gold = bool(set(record["cited"]) & set(record["gold"]))
    if record["type"] == "partially":
        correct, false_abstention = cited_gold, abstained and not record["cited"]
    else:
        correct, false_abstention = not abstained and cited_gold, abstained
    return {
        "cited_gold": float(correct),
        "false_abstention": float(false_abstention),
        "retrieved_gold": float(bool(set(record["retrieved"]) & set(record["gold"]))),
    }


def qa_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [qa_scores(r) for r in records]
    answerable = [s for s in scores if "cited_gold" in s]
    absent = [s for s in scores if "abstained_correctly" in s]
    predicted_absent = sum(1 for r in records if r["status"] == AnswerStatus.NOT_IN_LEASE.value)
    true_absent = sum(s["abstained_correctly"] for s in absent)
    lease_says = [
        st for r in records for st in r["statements"] if st["kind"] == StatementKind.LEASE_SAYS
    ]
    summary: dict[str, Any] = {
        "cited_gold": _est(bootstrap([s["cited_gold"] for s in answerable])),
        "false_abstention": _est(bootstrap([s["false_abstention"] for s in answerable])),
        "abstention_recall": _est(bootstrap([s["abstained_correctly"] for s in absent])),
        "abstention_precision": round(true_absent / predicted_absent, 3)
        if predicted_absent
        else None,
        "retrieved_gold": _est(bootstrap([s["retrieved_gold"] for s in answerable])),
        "unverified_rate": round(mean([0.0 if st["verified"] else 1.0 for st in lease_says]), 3),
        "invalid_citations": sum(r["invalid_citations"] for r in records),
        "status_by_type": {
            t: dict(Counter(r["status"] for r in records if r["type"] == t))
            for t in ("answerable", "partially", "absent")
        },
        "latency_ms": _percentile_summary([r["model_ms"] for r in records if r["model_ms"]]),
    }
    for style in ("lease_vocabulary", "paraphrase"):
        subset = [
            s["cited_gold"]
            for s, r in zip(scores, records, strict=True)
            if "cited_gold" in s and r["style"] == style
        ]
        summary[f"cited_gold[{style}]"] = _est(bootstrap(subset))
    for author in ("assistant", "user"):
        by_author = [
            (s, r) for s, r in zip(scores, records, strict=True) if r.get("author") == author
        ]
        summary[f"cited_gold[by {author}]"] = _est(
            bootstrap([s["cited_gold"] for s, _ in by_author if "cited_gold" in s])
        )
        summary[f"abstention_recall[by {author}]"] = _est(
            bootstrap(
                [s["abstained_correctly"] for s, _ in by_author if "abstained_correctly" in s]
            )
        )
    return summary


# --- Helpers ---------------------------------------------------------------------------------


def _question_fields(q: Question) -> dict[str, Any]:
    return {
        "id": q.id,
        "lease": q.lease,
        "question": q.question,
        "type": q.type,
        "style": q.style,
        "gold": q.gold,
        "author": q.author,
    }


def _est(estimate: Any) -> dict[str, Any]:
    return {
        "value": round(estimate.value, 3),
        "low": round(estimate.low, 3),
        "high": round(estimate.high, 3),
        "n": estimate.n,
    }


def _percentile_summary(values: list[int]) -> dict[str, int]:
    if not values:
        return {}
    ordered = sorted(values)
    return {"p50": ordered[len(ordered) // 2], "p90": ordered[int(0.9 * (len(ordered) - 1))]}


def dataset_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


# --- Lease analysis ----------------------------------------------------------------------------


def normalise_value(text: str) -> str:
    """For value matching: lower-case, no commas, no trailing ".00", single spaces."""
    text = re.sub(r"(\d)\.00\b", r"\1", text.lower().replace(",", ""))
    return " ".join(text.split())


def run_analysis(
    ctx: Context,
    dataset: AnalysisDataset,
    split: str,
    *,
    model: str,
    cache_dir: Path,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    chat = CachingChatModel(
        OllamaChatModel(
            model,
            host=ctx.settings.ollama_host,
            num_ctx=ctx.settings.llm_num_ctx,
            timeout_seconds=ctx.settings.llm_timeout_seconds,
        ),
        cache_dir,
        options={"think": False, "num_ctx": ctx.settings.llm_num_ctx},
    )
    analyser = LeaseAnalyser(SearchService(ctx.session, embedder=ctx.embedder), chat)
    repository = DocumentRepository(ctx.session)
    terms = dataset.select(split)
    leases = list(dict.fromkeys(t.lease for t in terms))
    records: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    for lease in leases:
        if progress:
            progress(lease)
        document_id = ctx.documents[lease]
        document = repository.get(document_id, with_pages=True)
        assert document is not None  # ingested by open_context
        result = analyser.analyse(
            document_id,
            repository.list_chunks(document_id),
            {p.page_number: p.text for p in document.pages},
        )
        produced = {t.key: t for t in result.key_terms}
        for expected in (t for t in terms if t.lease == lease):
            term = produced[expected.key]
            cited = sorted({c.section_number or PREAMBLE for c in term.citations})
            records.append(
                {
                    "id": f"{lease}:{expected.key}",
                    "lease": lease,
                    "key": expected.key,
                    "expected_statuses": expected.statuses,
                    "expected_clauses": expected.clauses,
                    "expected_values": expected.values,
                    "status": term.status.value,
                    "summary": term.summary,
                    "cited": cited,
                    "citations": [
                        {
                            "id": c.sentence_id,
                            "clause": c.section_number or PREAMBLE,
                            "text": c.text,
                        }
                        for c in term.citations
                    ],
                    "notices": term.notices,
                }
            )
        for flag in result.flags:
            flags.append(
                {
                    "lease": lease,
                    "category": flag.category.value,
                    "topic": flag.topic,
                    "quote": flag.quote,
                    # What the flag asserts, for judging and labelling.
                    "reason": f"{FLAG_CLAIMS[flag.category.value]}: {flag.topic}. "
                    f'Quoted: "{flag.quote}"',
                    "question_to_ask": flag.question_to_ask,
                    "citations": [
                        {
                            "id": c.sentence_id,
                            "clause": c.section_number or PREAMBLE,
                            "text": c.text,
                        }
                        for c in flag.citations
                    ],
                }
            )
    must = [m for m in dataset.must_flag if m.lease in leases]
    flagged = {(f["lease"], c["clause"]) for f in flags for c in f["citations"]}
    must_records: list[dict[str, Any]] = [
        {
            "lease": m.lease,
            "clause": m.clause,
            "why": m.why,
            "found": (m.lease, m.clause) in flagged,
        }
        for m in must
    ]
    summary = analysis_summary(records, flags)
    summary["must_flag_recall"] = _est(bootstrap([float(m["found"]) for m in must_records]))
    return {
        "records": records,
        "flags": flags,
        "must_flag": must_records,
        "summary": summary,
        "cache": {"hits": chat.hits, "misses": chat.misses},
        "prompt_version": ANALYSIS_PROMPT_VERSION,
    }


def analysis_scores(record: dict[str, Any]) -> dict[str, float]:
    status_ok = record["status"] in record["expected_statuses"]
    cited_ok = not record["expected_clauses"] or bool(
        set(record["cited"]) & set(record["expected_clauses"])
    )
    scores = {
        "term_correct": float(status_ok and cited_ok),
        "invented_figures": float(any("figures not found" in n for n in record["notices"])),
    }
    if record["expected_values"]:
        summary = normalise_value(record["summary"])
        scores["values_correct"] = float(
            all(normalise_value(v) in summary for v in record["expected_values"])
        )
    return scores


FLAG_CLAIMS = {
    "deadline_or_penalty": "A deadline, fee or penalty for the tenant",
    "blank_or_incomplete": "A blank still to be filled in",
}


def analysis_summary(records: list[dict[str, Any]], flags: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [analysis_scores(r) for r in records]
    summary: dict[str, Any] = {
        "term_correct": _est(bootstrap([s["term_correct"] for s in scores])),
        "values_correct": _est(
            bootstrap([s["values_correct"] for s in scores if "values_correct" in s])
        ),
        "invented_figures": int(sum(s["invented_figures"] for s in scores)),
        "flags_per_lease": dict(Counter(f["lease"] for f in flags)),
    }
    for lease in dict.fromkeys(r["lease"] for r in records):
        subset = [
            s["term_correct"] for s, r in zip(scores, records, strict=True) if r["lease"] == lease
        ]
        summary[f"term_correct[{lease}]"] = f"{int(sum(subset))}/{len(subset)}"
    return summary
