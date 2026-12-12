"""Question answering: retrieve the relevant chunks, ask the model, ground its answer.

Privacy: questions and answers are never logged; logs carry ids, counts and timings.
"""

import logging
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from leaselens.db.models import Document, QuestionRecord
from leaselens.db.repositories import DocumentRepository, QuestionRepository
from leaselens.llm.base import ChatModel, LLMOutputError, LLMUnavailableError, LLMUsage, stream_json
from leaselens.qa.grounding import (
    AnswerStatus,
    GroundedAnswer,
    GroundedStatement,
    ModelAnswer,
    ModelStatement,
    StatementKind,
    ground_answer,
    ground_statement,
    sentence_index,
)
from leaselens.qa.prompts import QA_PROMPT_VERSION, QA_SYSTEM_PROMPT, qa_user_prompt
from leaselens.qa.rewrite import (
    REWRITE_SYSTEM_PROMPT,
    Exchange,
    ModelRewrite,
    rewrite_user_prompt,
    same_question,
)
from leaselens.qa.sources import (
    WHOLE_LEASE_MAX_CHARS,
    ChunkLike,
    Source,
    build_sources,
    render_sources,
)
from leaselens.qa.streaming import AnswerCollector
from leaselens.services.errors import DocumentNotFoundError, QuestionNotFoundError
from leaselens.services.search_service import SearchMode, SearchResult, SearchService

logger = logging.getLogger(__name__)

QAContext = Literal["auto", "retrieval", "whole_lease"]


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    document_id: uuid.UUID
    asked_as: str | None  # the rewritten question, when a follow-up was rewritten
    answer: GroundedAnswer
    sources: tuple[Source, ...]
    context: Literal["whole_lease", "retrieval"]  # what the answer was based on
    retrieval: SearchResult | None  # None when the whole lease was used
    model: str | None  # None if the model was not called (nothing retrieved)
    usage: LLMUsage | None
    notices: tuple[str, ...]


# --- Events of a streamed answer ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reading:
    """The lease is being read: the first event, sent before the model is called."""

    pages: int
    context: Literal["whole_lease", "retrieval"]


@dataclass(frozen=True, slots=True)
class Understanding:
    """A follow-up is being rewritten into a question that stands on its own."""


@dataclass(frozen=True, slots=True)
class Rewritten:
    """The follow-up, as it will be answered."""

    question: str


@dataclass(frozen=True, slots=True)
class StatusKnown:
    status: AnswerStatus


@dataclass(frozen=True, slots=True)
class StatementReady:
    """One finished statement, its citations already checked."""

    statement: GroundedStatement
    chunks: Mapping[uuid.UUID, ChunkLike]  # to describe the cited sentences' clauses


@dataclass(frozen=True, slots=True)
class Answered:
    """The complete, validated answer: always the last event of a finished answer."""

    answer: QuestionAnswer


QuestionEvent = Understanding | Rewritten | Reading | StatusKnown | StatementReady | Answered
_STATUSES = {s.value for s in AnswerStatus}


class QuestionService:
    """One instance per request."""

    def __init__(
        self,
        session: Session,
        search: SearchService,
        chat_model: ChatModel | None,
        *,
        top_k: int = 8,
        context: QAContext = "auto",
    ) -> None:
        """``context``: "auto" (the default) answers from the whole lease when it fits
        (WHOLE_LEASE_MAX_CHARS) and from the ``top_k`` retrieved chunks otherwise; "retrieval" and
        "whole_lease" force one method (used by the evaluation). Measured on the evaluation set,
        the whole lease answered as well or better and faster (ADR 0009)."""
        self._session = session
        self._documents = DocumentRepository(session)
        self._questions = QuestionRepository(session)
        self._search = search
        self._chat_model = chat_model
        self._top_k = top_k
        self._context = context

    def ask(
        self, document_id: uuid.UUID, question: str, previous: Sequence[Exchange] = ()
    ) -> QuestionAnswer:
        """Answer ``question`` from the lease (the whole lease if it fits, else the most
        relevant chunks). The same path as ``ask_stream``, consumed to the end.

        Raises:
            DocumentNotFoundError: no document with this id.
            LLMUnavailableError: the language model is switched off or unreachable.
            LLMOutputError: the model's reply was unusable.
        """
        for event in self.ask_stream(document_id, question, previous=previous):
            if isinstance(event, Answered):
                return event.answer
        raise AssertionError("the answer stream ended without an answer")

    def ask_stream(
        self,
        document_id: uuid.UUID,
        question: str,
        *,
        previous: Sequence[Exchange] = (),
        stop: Callable[[], bool] | None = None,
    ) -> Iterator[QuestionEvent]:
        """The answer as events, ending with ``Answered``. Checks that the model is on and the
        document exists before returning (raising the errors listed in ``ask``); errors after
        that are raised during iteration. ``stop`` is polled while the model writes: once it
        returns True the model is stopped and the events end without ``Answered``.

        ``previous``: earlier exchanges of the conversation. If given, the question is first
        rewritten to stand on its own (``qa.rewrite``) and the rewrite is what gets answered."""
        if self._chat_model is None:
            raise LLMUnavailableError(
                "Question answering is switched off (LEASELENS_LLM_PROVIDER=none)."
            )
        document = self._documents.get(document_id, with_pages=True)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")
        return self._events(self._chat_model, document, question, previous, stop or (lambda: False))

    def _events(
        self,
        model: ChatModel,
        document: Document,
        question: str,
        previous: Sequence[Exchange],
        stop: Callable[[], bool],
    ) -> Iterator[QuestionEvent]:
        document_id = document.id
        page_texts = {p.page_number: p.text for p in document.pages}
        notices: list[str] = []
        asked_as: str | None = None
        if previous:
            yield Understanding()
            try:
                rewrite = model.complete_json(
                    system=REWRITE_SYSTEM_PROMPT,
                    user=rewrite_user_prompt(question, previous),
                    schema=ModelRewrite,
                ).value.question.strip()
            except LLMOutputError:
                rewrite = ""
                notices.append(
                    "This follow-up couldn't be linked to the earlier questions, so it was "
                    "answered on its own."
                )
            if rewrite and not same_question(rewrite, question):
                asked_as = question = rewrite
                yield Rewritten(rewrite)
        retrieval: SearchResult | None = None
        sources: list[Source] | None = None
        if self._context != "retrieval":
            sources = build_sources(self._documents.list_chunks(document_id), page_texts)
            fits = len(render_sources(sources)) <= WHOLE_LEASE_MAX_CHARS
            if not (fits or self._context == "whole_lease"):
                sources = None
                notices.append(
                    "This lease is long, so the answer is based on the most relevant excerpts "
                    "rather than the whole lease."
                )
        if sources is None:
            retrieval = self._search.search(
                document_id, question, top_k=self._top_k, mode=SearchMode.HYBRID
            )
            notices.extend(retrieval.notices)
            sources = build_sources([hit.chunk for hit in retrieval.hits], page_texts)
        yield Reading(
            pages=document.page_count, context="retrieval" if retrieval else "whole_lease"
        )
        if retrieval is not None and not retrieval.hits:
            # Nothing to answer from; asking the model would invite an answer from thin air.
            yield Answered(
                QuestionAnswer(
                    document_id=document_id,
                    asked_as=asked_as,
                    answer=GroundedAnswer(AnswerStatus.NOT_IN_LEASE, (), False, 0),
                    context="retrieval",
                    sources=(),
                    retrieval=retrieval,
                    model=None,
                    usage=None,
                    notices=(*notices, "No lease text matched the question."),
                )
            )
            return
        yield from self._answer(
            model, document_id, question, asked_as, sources, retrieval, notices, stop
        )

    def _answer(
        self,
        model: ChatModel,
        document_id: uuid.UUID,
        question: str,
        asked_as: str | None,
        sources: list[Source],
        retrieval: SearchResult | None,
        notices: list[str],
        stop: Callable[[], bool],
    ) -> Iterator[QuestionEvent]:
        chunks = {source.chunk.id: source.chunk for source in sources}
        by_id = sentence_index(sources)
        collector = AnswerCollector()

        def released(statements: list[ModelStatement]) -> Iterator[QuestionEvent]:
            for model_statement in statements:
                statement, _ = ground_statement(model_statement, by_id)
                if statement is not None:
                    yield StatementReady(statement, chunks)

        stream = stream_json(
            model,
            system=QA_SYSTEM_PROMPT,
            user=qa_user_prompt(question, sources),
            schema=ModelAnswer,
        )
        try:
            while True:
                try:
                    delta = next(stream)
                except StopIteration as finished:
                    response = finished.value
                    break
                status, statements = collector.feed(delta)
                if status in _STATUSES:
                    yield StatusKnown(AnswerStatus(status))
                yield from released(statements)
                if stop():
                    logger.info("Answer on document id=%s stopped by the user", document_id)
                    return
        finally:
            stream.close()  # stops the model if we left early
        yield from released(collector.finish())

        answer = ground_answer(response.value, sources)
        notices.extend(_consistency_notices(answer))
        logger.info(
            "Answered question on document id=%s: status=%s grounded=%s statements=%d "
            "invalid_citations=%d prompt=%s context=%s",
            document_id,
            answer.status,
            answer.grounded,
            len(answer.statements),
            answer.invalid_citations,
            QA_PROMPT_VERSION,
            "whole_lease" if retrieval is None else "retrieval",
        )
        used: Literal["whole_lease", "retrieval"] = "retrieval" if retrieval else "whole_lease"
        yield Answered(
            QuestionAnswer(
                document_id=document_id,
                asked_as=asked_as,
                answer=answer,
                context=used,
                sources=tuple(sources),
                retrieval=retrieval,
                model=response.model,
                usage=response.usage,
                notices=tuple(notices),
            )
        )


class QuestionHistory:
    """Saved questions and answers for a document (the Ask tab's history)."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._documents = DocumentRepository(session)
        self._questions = QuestionRepository(session)

    def record(
        self, document_id: uuid.UUID, question: str, answer: dict[str, object]
    ) -> QuestionRecord:
        """Save an answered question. ``answer`` is the response exactly as returned."""
        record = QuestionRecord(document_id=document_id, question=question, answer=answer)
        self._questions.add(record)
        self._session.commit()
        return record

    def rate(
        self,
        document_id: uuid.UUID,
        question_id: uuid.UUID,
        feedback: Literal["up", "down"] | None,
        note: str | None,
    ) -> QuestionRecord:
        """Record (or with None, remove) the user's rating of a saved answer."""
        self._require(document_id)
        record = self._questions.get(document_id, question_id)
        if record is None:
            raise QuestionNotFoundError(f"No saved question with id {question_id}.")
        record.feedback = feedback
        record.feedback_note = (note or None) if feedback == "down" else None
        self._session.commit()
        logger.info("Feedback %s on question id=%s", feedback, question_id)
        return record

    def entries(self, document_id: uuid.UUID) -> list[QuestionRecord]:
        self._require(document_id)
        return self._questions.list_for_document(document_id)

    def clear(self, document_id: uuid.UUID) -> int:
        self._require(document_id)
        removed = self._questions.delete_for_document(document_id)
        self._session.commit()
        logger.info("Cleared %d saved question(s) for document id=%s", removed, document_id)
        return removed

    def _require(self, document_id: uuid.UUID) -> None:
        if self._documents.get(document_id) is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")


def _consistency_notices(answer: GroundedAnswer) -> list[str]:
    """Flag answers whose own parts disagree, so the reader knows to be careful."""
    notices = []
    if answer.status is not AnswerStatus.NOT_IN_LEASE and not answer.grounded:
        notices.append(
            "The model gave an answer but cited no lease text, so it could not be checked "
            "against the lease. Treat it as unverified."
        )
    unverified = sum(
        1 for s in answer.statements if s.kind is StatementKind.LEASE_SAYS and not s.verified
    )
    if unverified:
        notices.append(
            f"{unverified} statement(s) about the lease had no valid citation and are marked "
            "unverified."
        )
    if answer.invalid_citations:
        notices.append(
            f"The model cited {answer.invalid_citations} sentence ID(s) that do not exist; "
            "they were removed."
        )
    return notices
