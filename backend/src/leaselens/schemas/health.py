"""API schemas for the health endpoint."""

from typing import Literal

from pydantic import BaseModel

from leaselens.core.config import Environment


class HealthResponse(BaseModel):
    """Liveness information about the running service."""

    status: Literal["ok"]
    version: str
    environment: Environment
