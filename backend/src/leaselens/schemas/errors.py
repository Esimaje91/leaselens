"""Uniform error response body used by every endpoint."""

from typing import Any

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str  # stable, machine-readable (e.g. "not_a_pdf"); clients should branch on this
    message: str  # human-readable; wording may change
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
