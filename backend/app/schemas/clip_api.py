from __future__ import annotations

import uuid
from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict

from app.core.config import ClipStatusEnum, ClipWarningEnum, ScoreCriterionEnum
from app.schemas.clips import ClipOptions, Position, Rating, Score, SourceInterval, _StrictModel
from app.schemas.job import JobStatusResponseSchema
from app.schemas.transcript import Seconds


class ClipStatusUpdate(_StrictModel):
    status: Literal[ClipStatusEnum.APPROVED, ClipStatusEnum.REJECTED]


class IntervalResponse(SourceInterval):
    text: str


class ClipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    job_id: Optional[uuid.UUID]
    topic_id: Optional[uuid.UUID]
    status: ClipStatusEnum
    position: Position
    title: str
    rationale: str
    intervals: List[IntervalResponse]
    duration_seconds: Seconds
    warnings: List[ClipWarningEnum]
    score: Optional[Score]
    score_breakdown: Optional[Dict[ScoreCriterionEnum, Rating]]
    options: ClipOptions
    ai_generated: bool
    llm_provider: str
    llm_model: str
    prompt_versions: Dict[str, str]
    created_at: datetime
    updated_at: datetime
    reviewed_at: Optional[datetime]


class TopicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    position: Position
    first_sentence: Position
    last_sentence: Position
    start: Seconds
    end: Seconds
    title: str
    summary: str
    ai_generated: bool
    llm_provider: str
    llm_model: str


class ClipListResponse(BaseModel):
    job: Optional[JobStatusResponseSchema]
    clips: List[ClipResponse]
