"""API schemas for lease analysis. The result format itself is ``leaselens.analysis.schema``."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from leaselens.analysis.schema import AnalysisProgress, AnalysisResult
from leaselens.schemas.questions import DISCLAIMER


class AnalysisResponse(BaseModel):
    document_id: uuid.UUID
    status: Literal["running", "complete", "failed"]
    model: str
    prompt_version: str = Field(description="Identifies the prompts and result format used.")
    started_at: datetime
    completed_at: datetime | None
    progress: AnalysisProgress | None = Field(
        default=None, description="While running: the current step. Null otherwise."
    )
    error: str | None = Field(description="Why it failed; null unless status is failed.")
    result: AnalysisResult | None = Field(description="Present once status is complete.")
    disclaimer: str = DISCLAIMER
