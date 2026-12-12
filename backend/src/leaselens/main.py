"""FastAPI application factory.

Run with:  uv run uvicorn leaselens.main:create_app --factory --reload
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from leaselens import __version__
from leaselens.api.error_handlers import register_exception_handlers
from leaselens.api.frontend import mount_frontend
from leaselens.api.middleware import add_request_context
from leaselens.api.router import api_router
from leaselens.core.config import Settings, get_settings
from leaselens.core.logging import configure_logging
from leaselens.db.session import create_db_engine, create_session_factory
from leaselens.llm.providers import build_chat_model
from leaselens.retrieval.providers import build_embedder, build_reranker
from leaselens.services.analysis_service import AnalysisRunner
from leaselens.storage.file_store import LocalFileStore

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a fully configured FastAPI app.

    Passing ``settings`` explicitly (as tests do) builds an isolated app; omitting it reads the
    environment via ``get_settings()``.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    # Creating the engine doesn't connect; the first request (or /health/ready) does.
    engine = create_db_engine(settings.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()  # close pooled connections on shutdown

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Educational lease review tool. Not a substitute for legal advice.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = create_session_factory(engine)
    app.state.file_store = LocalFileStore(settings.storage_dir)
    # Models load lazily on first use, so building these is cheap and needs no network.
    app.state.embedder = build_embedder(settings)
    app.state.reranker = build_reranker(settings)
    app.state.chat_model = build_chat_model(settings)  # no connection until first use
    app.state.analysis_runner = AnalysisRunner(app.state.session_factory, app.state)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)
    add_request_context(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    if settings.frontend_dist is not None:
        mount_frontend(app, settings.frontend_dist, settings.api_prefix)  # last: it catches all

    logger.info(
        "Created %s v%s (environment=%s, embeddings=%s, reranker=%s, llm=%s)",
        settings.app_name,
        __version__,
        settings.environment,
        settings.embedding_provider,
        settings.reranker,
        f"{settings.llm_provider}:{settings.llm_model}",
    )
    return app
