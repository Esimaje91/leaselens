"""Lease analysis as a background job.

``start`` records a ``running`` row and returns at once; ``AnalysisRunner.run`` does the work after
the HTTP response is sent (FastAPI background task) in its own database session, and stores the
result or the error. An analysis takes minutes on a local model, longer than a browser waits for
a request.

Jobs live in this process only. If the server stops mid-analysis, the row would stay ``running``
forever, so the runner tracks which analyses *this process* is running; a ``running`` row it
doesn't know about was interrupted, and is reported (and stored) as failed.

Privacy: logs carry ids, counts and timings, never lease text or results.
"""

import logging
import threading
import uuid
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from leaselens.analysis.analyser import LeaseAnalyser
from leaselens.analysis.prompts import ANALYSIS_PROMPT_VERSION
from leaselens.analysis.schema import AnalysisProgress, AnalysisResult, AnalysisUsage, KeyTerm
from leaselens.core.exceptions import LeaseLensError
from leaselens.db.models import LeaseAnalysis
from leaselens.db.repositories import AnalysisRepository, DocumentRepository
from leaselens.llm.base import ChatModel, LLMUnavailableError
from leaselens.retrieval.embeddings import Embedder
from leaselens.retrieval.rerank import Reranker
from leaselens.services.errors import DocumentNotFoundError
from leaselens.services.search_service import SearchService

logger = logging.getLogger(__name__)

RUNNING, COMPLETE, FAILED = "running", "complete", "failed"
INTERRUPTED = "The analysis was interrupted (the server stopped). Start it again."


class AnalysisNotFoundError(LeaseLensError):
    status_code = 404
    code = "analysis_not_found"


class AnalysisStopped(Exception):  # noqa: N818  # a signal, not an error
    """Raised inside a running analysis once the user has stopped it."""


class Models(Protocol):
    """Where the runner finds the configured models (the app's state), read at use time."""

    chat_model: ChatModel | None
    embedder: Embedder | None
    reranker: Reranker | None


class AnalysisRunner:
    """Runs analyses in the background. One instance per app (holds the in-process job set)."""

    def __init__(self, session_factory: sessionmaker[Session], models: Models) -> None:
        self._session_factory = session_factory
        self._models = models
        self._active: set[uuid.UUID] = set()
        self._stopped: set[uuid.UUID] = set()
        self._lock = threading.Lock()

    @property
    def chat_model(self) -> ChatModel | None:
        return self._models.chat_model

    def claim(self, analysis_id: uuid.UUID) -> None:
        with self._lock:
            self._active.add(analysis_id)

    def is_active(self, analysis_id: uuid.UUID) -> bool:
        with self._lock:
            return analysis_id in self._active

    def stop(self, analysis_id: uuid.UUID) -> None:
        """Ask a running analysis to stop. It stops before its next step (a step already sent
        to the model finishes first)."""
        with self._lock:
            if analysis_id in self._active:
                self._stopped.add(analysis_id)

    def _check_stopped(self, analysis_id: uuid.UUID) -> None:
        with self._lock:
            if analysis_id in self._stopped:
                raise AnalysisStopped

    def run(self, analysis_id: uuid.UUID) -> None:
        """The background task. Never raises: every outcome is stored on the row."""
        try:
            with self._session_factory() as session:
                self._run(session, analysis_id)
        except Exception:
            logger.exception("Analysis id=%s crashed before its outcome was stored", analysis_id)
        finally:
            with self._lock:
                self._active.discard(analysis_id)
                self._stopped.discard(analysis_id)

    def _run(self, session: Session, analysis_id: uuid.UUID) -> None:
        analysis = AnalysisRepository(session).get(analysis_id)
        chat_model = self._models.chat_model
        if analysis is None:
            return
        if chat_model is None:
            _finish(session, analysis_id, FAILED, error="The language model is switched off.")
            return
        documents = DocumentRepository(session)
        document = documents.get(analysis.document_id, with_pages=True)
        try:
            if document is None:
                raise DocumentNotFoundError("The document was deleted.")
            search = SearchService(
                session, embedder=self._models.embedder, reranker=self._models.reranker
            )
            result = LeaseAnalyser(search, chat_model).analyse(
                document.id,
                documents.list_chunks(document.id),
                {p.page_number: p.text for p in document.pages},
                progress=lambda step: self._record_progress(analysis_id, step),
                key_terms_ready=lambda terms, whole: self._record_key_terms(
                    analysis_id, terms, whole
                ),
            )
        except AnalysisStopped:
            session.rollback()
            stopped = AnalysisRepository(session).get(analysis_id)
            if stopped is not None:  # normally already deleted by AnalysisService.stop
                session.delete(stopped)
                session.commit()
            logger.info("Analysis id=%s stopped by the user", analysis_id)
            return
        except LeaseLensError as exc:
            session.rollback()
            _finish(session, analysis_id, FAILED, error=exc.message)
            logger.warning("Analysis id=%s failed: %s", analysis_id, exc.code)
            return
        except Exception:
            session.rollback()
            _finish(session, analysis_id, FAILED, error="An unexpected error occurred.")
            logger.exception("Analysis id=%s failed unexpectedly", analysis_id)
            return
        _finish(session, analysis_id, COMPLETE, result=result.model_dump(mode="json"))
        logger.info(
            "Analysis id=%s complete: %d terms, %d flags, %d LLM calls, %.0f s",
            analysis_id,
            len(result.key_terms),
            len(result.flags),
            result.usage.llm_calls,
            result.usage.seconds,
        )

    def _record_progress(self, analysis_id: uuid.UUID, step: AnalysisProgress) -> None:
        """Stored in a session of its own, so the analysis' session is never committed midway."""
        self._check_stopped(analysis_id)
        with self._session_factory() as session:
            analysis = AnalysisRepository(session).get(analysis_id)
            if analysis is not None and analysis.status == RUNNING:
                analysis.progress = step.model_dump(mode="json")
                session.commit()

    def _record_key_terms(
        self, analysis_id: uuid.UUID, key_terms: list[KeyTerm], read_whole_lease: bool
    ) -> None:
        """Saves the key terms while the clauses are still being checked, so they can be read
        early. The result is marked incomplete by the row's ``running`` status."""
        self._check_stopped(analysis_id)
        partial = AnalysisResult(
            key_terms=key_terms,
            flags=[],
            read_whole_lease=read_whole_lease,
            notices=[],
            usage=AnalysisUsage(llm_calls=0, prompt_tokens=0, output_tokens=0, seconds=0),
        )
        with self._session_factory() as session:
            analysis = AnalysisRepository(session).get(analysis_id)
            if analysis is not None and analysis.status == RUNNING:
                analysis.result = partial.model_dump(mode="json")
                session.commit()


def _outdated(analysis: LeaseAnalysis) -> bool:
    """A finished analysis from older prompts: its stored result may not fit today's format."""
    return analysis.status == COMPLETE and analysis.prompt_version != ANALYSIS_PROMPT_VERSION


def _finish(
    session: Session,
    analysis_id: uuid.UUID,
    status: str,
    *,
    result: dict[str, object] | None = None,
    error: str | None = None,
) -> None:
    analysis = AnalysisRepository(session).get(analysis_id)
    if analysis is None:  # the document (and its analysis) was deleted meanwhile
        return
    session.refresh(analysis)  # progress was written by other sessions; see it, then clear it
    analysis.status, analysis.result, analysis.error = status, result, error
    analysis.progress = None
    analysis.completed_at = datetime.now(UTC)
    session.commit()


class AnalysisService:
    """Request-scoped: start an analysis or read its state."""

    def __init__(self, session: Session, runner: AnalysisRunner) -> None:
        self._session = session
        self._documents = DocumentRepository(session)
        self._analyses = AnalysisRepository(session)
        self._runner = runner

    def start(self, document_id: uuid.UUID, *, refresh: bool) -> tuple[LeaseAnalysis, bool]:
        """Return the document's analysis, starting one if there is none (or ``refresh``).

        The bool is True if a new run was started; the caller must then schedule
        ``AnalysisRunner.run(analysis.id)``. A run already in progress is never restarted.

        Raises:
            DocumentNotFoundError, LLMUnavailableError (language model switched off).
        """
        chat_model = self._runner.chat_model
        if chat_model is None:
            raise LLMUnavailableError(
                "Lease analysis is switched off (LEASELENS_LLM_PROVIDER=none)."
            )
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")

        analysis = self._current(document_id)
        if analysis is not None:
            if analysis.status == RUNNING:
                return analysis, False  # never start a second run of the same lease
            if analysis.status == COMPLETE and not refresh and not _outdated(analysis):
                return analysis, False  # saved result; refresh=True re-runs it
            # FAILED, or made by older prompts in an older format: start again.
        if analysis is None:
            analysis = LeaseAnalysis(document_id=document_id)
            self._analyses.add(analysis)
        analysis.status = RUNNING
        analysis.model = chat_model.model_id
        analysis.prompt_version = ANALYSIS_PROMPT_VERSION
        analysis.result = None
        analysis.progress = None
        analysis.error = None
        analysis.started_at = datetime.now(UTC)
        analysis.completed_at = None
        self._session.commit()
        self._runner.claim(analysis.id)
        logger.info("Analysis id=%s of document id=%s started", analysis.id, document_id)
        return analysis, True

    def get(self, document_id: uuid.UUID) -> LeaseAnalysis:
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        analysis = self._current(document_id)
        if analysis is None or _outdated(analysis):
            raise AnalysisNotFoundError(
                f"Document {document_id} has not been analysed with the current version. "
                "Start with POST .../analysis."
            )
        return analysis

    def stop(self, document_id: uuid.UUID) -> None:
        """Stop a running analysis, or remove a finished one, so the lease shows as not
        summarised. Raises DocumentNotFoundError."""
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        analysis = self._analyses.get_for_document(document_id)
        if analysis is None:
            return
        self._runner.stop(analysis.id)
        self._session.delete(analysis)
        self._session.commit()
        logger.info("Analysis id=%s of document id=%s removed", analysis.id, document_id)

    def _current(self, document_id: uuid.UUID) -> LeaseAnalysis | None:
        """The stored analysis, with an orphaned 'running' row (from a stopped server) marked
        failed."""
        analysis = self._analyses.get_for_document(document_id)
        if (
            analysis is not None
            and analysis.status == RUNNING
            and not self._runner.is_active(analysis.id)
        ):
            analysis.status, analysis.error = FAILED, INTERRUPTED
            analysis.completed_at = datetime.now(UTC)
            self._session.commit()
            logger.warning("Analysis id=%s was interrupted; marked failed", analysis.id)
        return analysis
