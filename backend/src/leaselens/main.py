"""FastAPI application factory.

Run with:  uv run uvicorn leaselens.main:create_app --factory --reload
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from leaselens import __version__
from leaselens.api.error_handlers import register_exception_handlers
from leaselens.api.router import api_router
from leaselens.core.config import Settings, get_settings
from leaselens.core.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a fully configured FastAPI app.

    Passing ``settings`` explicitly (as tests do) builds an isolated app; omitting it reads the
    environment via ``get_settings()``.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Educational lease review tool. Not a substitute for legal advice.",
    )
    app.state.settings = settings

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)

    logger.info(
        "Created %s v%s (environment=%s)", settings.app_name, __version__, settings.environment
    )
    return app
