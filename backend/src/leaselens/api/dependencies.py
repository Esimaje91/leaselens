"""Shared FastAPI dependencies.

Everything is read from ``app.state`` (populated by ``create_app``), so an app built with test
settings is guaranteed to use the test database and storage directory in every route.
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from leaselens.core.config import Settings
from leaselens.llm.base import ChatModel
from leaselens.retrieval.embeddings import Embedder
from leaselens.retrieval.rerank import Reranker
from leaselens.services.analysis_service import AnalysisRunner, AnalysisService
from leaselens.services.document_service import DocumentService
from leaselens.services.embedding_service import EmbeddingService
from leaselens.services.question_service import QuestionHistory, QuestionService
from leaselens.services.search_service import SearchService


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_db_session(request: Request) -> Iterator[Session]:
    """One session per request, always closed afterwards (returning its connection to the pool)."""
    with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_db_session)]


def get_embedder(request: Request) -> Embedder | None:
    embedder: Embedder | None = request.app.state.embedder
    return embedder


def get_reranker(request: Request) -> Reranker | None:
    reranker: Reranker | None = request.app.state.reranker
    return reranker


EmbedderDep = Annotated[Embedder | None, Depends(get_embedder)]
RerankerDep = Annotated[Reranker | None, Depends(get_reranker)]


def get_embedding_service(session: SessionDep, embedder: EmbedderDep) -> EmbeddingService:
    return EmbeddingService(session, embedder)


EmbeddingServiceDep = Annotated[EmbeddingService, Depends(get_embedding_service)]


def get_document_service(
    request: Request, session: SessionDep, embeddings: EmbeddingServiceDep
) -> DocumentService:
    return DocumentService(session, request.app.state.file_store, embeddings)


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]


def get_search_service(
    session: SessionDep, embedder: EmbedderDep, reranker: RerankerDep
) -> SearchService:
    return SearchService(session, embedder=embedder, reranker=reranker)


SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]


def get_chat_model(request: Request) -> ChatModel | None:
    chat_model: ChatModel | None = request.app.state.chat_model
    return chat_model


ChatModelDep = Annotated[ChatModel | None, Depends(get_chat_model)]


def get_question_service(
    session: SessionDep,
    search: SearchServiceDep,
    chat_model: ChatModelDep,
    settings: SettingsDep,
) -> QuestionService:
    return QuestionService(
        session, search, chat_model, top_k=settings.qa_top_k, context=settings.qa_context
    )


QuestionServiceDep = Annotated[QuestionService, Depends(get_question_service)]


def get_analysis_runner(request: Request) -> AnalysisRunner:
    runner: AnalysisRunner = request.app.state.analysis_runner
    return runner


AnalysisRunnerDep = Annotated[AnalysisRunner, Depends(get_analysis_runner)]


def get_analysis_service(session: SessionDep, runner: AnalysisRunnerDep) -> AnalysisService:
    return AnalysisService(session, runner)


AnalysisServiceDep = Annotated[AnalysisService, Depends(get_analysis_service)]


def get_question_history(session: SessionDep) -> QuestionHistory:
    return QuestionHistory(session)


QuestionHistoryDep = Annotated[QuestionHistory, Depends(get_question_history)]
