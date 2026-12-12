"""Health check routes.

- ``/health``: liveness. Is the process up? Never touches dependencies, so a database outage doesn't
  make an orchestrator restart a healthy process.
- ``/health/ready``: readiness, part by part: database (required), language model, embeddings.
"""

from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from leaselens import __version__
from leaselens.api.dependencies import ChatModelDep, EmbedderDep, SessionDep, SettingsDep
from leaselens.schemas.errors import ErrorResponse
from leaselens.schemas.health import ComponentStatus, HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])

_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "The database is unreachable."}
}


@router.get("/health", response_model=HealthResponse)
async def health(settings: SettingsDep) -> HealthResponse:
    """Report that the service process is up."""
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)


@router.get("/health/ready", response_model=ReadinessResponse, responses=_UNAVAILABLE)
def readiness(
    session: SessionDep, chat_model: ChatModelDep, embedder: EmbedderDep
) -> ReadinessResponse:
    """Check each part. A database failure becomes a 503 via the OperationalError handler."""
    session.execute(text("SELECT 1"))
    if chat_model is None:
        llm = ComponentStatus(status="disabled", model=None, detail=None)
    else:
        problem = chat_model.check()
        llm = ComponentStatus(
            status="unavailable" if problem else "ok", model=chat_model.model_id, detail=problem
        )
    embeddings = (
        ComponentStatus(status="ok", model=embedder.model_id, detail=None)
        if embedder
        else ComponentStatus(status="disabled", model=None, detail=None)
    )
    return ReadinessResponse(
        status="degraded" if llm.status == "unavailable" else "ok",
        database="ok",
        llm=llm,
        embeddings=embeddings,
    )
