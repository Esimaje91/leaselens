"""API schemas for the health endpoint."""

from typing import Literal

from pydantic import BaseModel, Field

from leaselens.core.config import Environment


class HealthResponse(BaseModel):
    """Liveness information about the running service."""

    status: Literal["ok"]
    version: str
    environment: Environment


class ComponentStatus(BaseModel):
    status: Literal["ok", "unavailable", "disabled"]
    model: str | None = Field(description="The configured model, if any.")
    detail: str | None = Field(description="What's wrong, in words a user can act on.")


class ReadinessResponse(BaseModel):
    """Whether the service can work, part by part. The database is required (if it's down, the
    endpoint returns 503); without the language model, upload and search still work, so the
    status is "degraded" rather than an error."""

    status: Literal["ok", "degraded"]
    database: Literal["ok"]
    llm: ComponentStatus
    embeddings: ComponentStatus
