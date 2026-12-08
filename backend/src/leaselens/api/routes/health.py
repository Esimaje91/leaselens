"""Health check routes.

- ``/health``: liveness. Is the process up? Never touches dependencies, so a database outage doesn't
  make an orchestrator restart a healthy process.
- ``/health/ready``: readiness. Can the service do useful work right now (database reachable)?
"""

from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from leaselens import __version__
from leaselens.api.dependencies import SessionDep, SettingsDep
from leaselens.schemas.errors import ErrorResponse
from leaselens.schemas.health import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])

_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "The database is unreachable."}
}


@router.get("/health", response_model=HealthResponse)
async def health(settings: SettingsDep) -> HealthResponse:
    """Report that the service process is up."""
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)


@router.get("/health/ready", response_model=ReadinessResponse, responses=_UNAVAILABLE)
def readiness(session: SessionDep) -> ReadinessResponse:
    """Check the database answers. A failure becomes a 503 via the OperationalError handler."""
    session.execute(text("SELECT 1"))
    return ReadinessResponse(status="ok", database="ok")
