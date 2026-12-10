"""Question answering: retrieve the relevant chunks, ask the model, ground its answer.

Privacy: questions and answers are never logged; logs carry ids, counts and timings.
"""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from leaselens.db.repositories import DocumentRepository
from leaselens.llm.base import ChatModel, LLMUnavailableError, LLMUsage
from leaselens.qa.grounding import (
    AnswerStatus,
    GroundedAnswer,
    ModelAnswer,
    StatementKind,
    ground_answer,
)
from leaselens.qa.prompts import QA_PROMPT_VERSION, QA_SYSTEM_PROMPT, qa_user_prompt
from leaselens.qa.sources import Source, build_sources
from leaselens.services.errors import DocumentNotFoundError
from leaselens.services.search_service import SearchMode, SearchResult, SearchService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    document_id: uuid.UUID
    answer: GroundedAnswer
    sources: tuple[Source, ...]
    retrieval: SearchResult
    model: str | None  # None if the model was not called (nothing retrieved)
    usage: LLMUsage | None
    notices: tuple[str, ...]


class QuestionService:
    """One instance per request."""

    def __init__(
        self,
        session: Session,
        search: SearchService,
        chat_model: ChatModel | None,
        *,
        top_k: int = 8,
    ) -> None:
        self._documents = DocumentRepository(session)
        self._search = search
        self._chat_model = chat_model
        self._top_k = top_k

    def ask(self, document_id: uuid.UUID, question: str) -> QuestionAnswer:
        """Answer ``question`` from the document's most relevant chunks.

        Raises:
            DocumentNotFoundError: no document with this id.
            LLMUnavailableError: the language model is switched off or unreachable.
            LLMOutputError: the model's reply was unusable.
        """
        if self._chat_model is None:
            raise LLMUnavailableError(
                "Question answering is switched off (LEASELENS_LLM_PROVIDER=none)."
            )
        document = self._documents.get(document_id, with_pages=True)
        if document is None:
            raise DocumentNotFoundError(f"No document with id {document_id}.")

        retrieval = self._search.search(
            document_id, question, top_k=self._top_k, mode=SearchMode.HYBRID
        )
        notices = list(retrieval.notices)
        if not retrieval.hits:
            # Nothing to answer from; asking the model would invite an answer from thin air.
            return QuestionAnswer(
                document_id=document_id,
                answer=GroundedAnswer(AnswerStatus.NOT_IN_LEASE, (), False, 0),
                sources=(),
                retrieval=retrieval,
                model=None,
                usage=None,
                notices=(*notices, "No lease text matched the question."),
            )

        sources = build_sources(
            [hit.chunk for hit in retrieval.hits], {p.page_number: p.text for p in document.pages}
        )
        response = self._chat_model.complete_json(
            system=QA_SYSTEM_PROMPT, user=qa_user_prompt(question, sources), schema=ModelAnswer
        )
        answer = ground_answer(response.value, sources)
        notices.extend(_consistency_notices(answer))

        logger.info(
            "Answered question on document id=%s: status=%s grounded=%s statements=%d "
            "invalid_citations=%d prompt=%s",
            document_id,
            answer.status,
            answer.grounded,
            len(answer.statements),
            answer.invalid_citations,
            QA_PROMPT_VERSION,
        )
        return QuestionAnswer(
            document_id=document_id,
            answer=answer,
            sources=tuple(sources),
            retrieval=retrieval,
            model=response.model,
            usage=response.usage,
            notices=tuple(notices),
        )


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
