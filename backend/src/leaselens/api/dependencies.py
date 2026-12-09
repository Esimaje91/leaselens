"""Shared FastAPI dependencies.

Everything is read from ``app.state`` (populated by ``create_app``), so an app built with test
settings is guaranteed to use the test database and storage directory in every route.
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from leaselens.core.config import Settings
from leaselens.services.document_service import DocumentService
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


def get_document_service(request: Request, session: SessionDep) -> DocumentService:
    return DocumentService(session, request.app.state.file_store)


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]


def get_search_service(session: SessionDep) -> SearchService:
    return SearchService(session)


SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]
