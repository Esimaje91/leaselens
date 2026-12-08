"""Health check route."""

from fastapi import APIRouter

from leaselens import __version__
from leaselens.api.dependencies import SettingsDep
from leaselens.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(settings: SettingsDep) -> HealthResponse:
    """Report that the service is up.

    Dependency checks (e.g. the database) are added once those dependencies exist.
    """
    return HealthResponse(status="ok", version=__version__, environment=settings.environment)
