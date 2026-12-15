from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, List, Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, computed_field, model_validator

from app.core.config import (
    ERROR_EVENT_CODE_NOT_ALLOWED,
    ERROR_EVENT_CODE_REQUIRED,
    ERROR_JOB_SOURCE_REQUIRED,
    ERROR_JOB_TIME_ORDER,
    ERROR_RENDER_PARTS_MISMATCH,
    FIRST_JOB_ATTEMPT,
    FIRST_SPEAKER_NUMBER,
    JOB_STEP_MESSAGES,
    LANGUAGE_CODE_PATTERN,
    PROGRESS_MAX,
    PROGRESS_MIN,
    VIDEO_START_SECONDS,
    get_settings,
)
from app.schemas.enums import (
    AcousticProfileEnum,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    JobTypeEnum,
)
from app.schemas.clips import ClipOptions, SourceInterval
from app.schemas.render import RenderPart, RenderSubtitles
from app.schemas.timecode import parse_time


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _StrictModel(BaseModel):
    # Unknown fields (e.g. a "video_path" sent by a client) are a 422 instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")


class IngestionParams(_StrictModel):
    job_type: Literal["ingestion"] = "ingestion"
    source_url: HttpUrl | None = None
    media_id: UUID | None = None  # reference to an upload
    time_start: str | None = None
    time_end: str | None = None

    @model_validator(mode="after")
    def _validate(self) -> IngestionParams:
        if (self.source_url is None) == (self.media_id is None):
            raise ValueError(ERROR_JOB_SOURCE_REQUIRED)
        start = parse_time(self.time_start) if self.time_start is not None else None
        end = parse_time(self.time_end) if self.time_end is not None else None

        if start is not None and end is not None and end <= start:
            raise ValueError(ERROR_JOB_TIME_ORDER)
        return self


class TranscriptionParams(_StrictModel):
    """The speech model is worker configuration; clients cannot choose it."""

    job_type: Literal["transcription"] = "transcription"
    media_id: UUID
    language: str = Field(default_factory=lambda: get_settings().default_language, pattern=LANGUAGE_CODE_PATTERN)
    acoustic_profile: AcousticProfileEnum | None = None
    max_speakers: int | None = Field(default=None, ge=FIRST_SPEAKER_NUMBER)


class ClipProposalParams(_StrictModel):
    job_type: Literal["clip_proposal"] = "clip_proposal"
    transcript_id: UUID
    options: ClipOptions


class ClipRenderParams(_StrictModel):
    job_type: Literal["clip_render"] = "clip_render"
    clip_id: UUID
    intervals: List[SourceInterval] = Field(min_length=1)  # the approved clip's intervals, kept for traceability (FR11)
    parts: List[RenderPart] = Field(min_length=1)  # what is cut, in play order: each interval plus its padding
    subtitles: Optional[RenderSubtitles] = None  # burned into the files; None for a project without subtitles

    @model_validator(mode="after")
    def _validate(self) -> ClipRenderParams:
        if len(self.parts) != len(self.intervals) or any(
            part.start > interval.start or part.end < interval.end
            for part, interval in zip(self.parts, self.intervals)
        ):
            raise ValueError(ERROR_RENDER_PARTS_MISMATCH)
        return self


JobParameters = Annotated[
    IngestionParams | TranscriptionParams | ClipProposalParams | ClipRenderParams, Field(discriminator="job_type")
]


class JobCreateSchema(_StrictModel):
    """Body of POST /projects/{project_id}/jobs.

    The project ID comes from the URL path and the type from parameters.job_type,
    so there are no two sources of truth that can disagree.
    """

    parameters: JobParameters

    @property
    def job_type(self) -> JobTypeEnum:
        return JobTypeEnum(self.parameters.job_type)


class JobCancelMessage(BaseModel):
    """API to workers: stop this job, whether it is running or still waiting in a queue."""

    job_id: UUID
    requested_at: datetime = Field(default_factory=_utcnow)


class JobRequestMessage(BaseModel):
    """API to worker: published to the jobs exchange with routing key = job_type."""

    job_id: UUID
    project_id: UUID
    attempt: int = Field(default=FIRST_JOB_ATTEMPT, ge=FIRST_JOB_ATTEMPT)
    parameters: JobParameters
    # Uploads only, set by the API and never by a client: the object storage upload to join, the target
    # file name and the original name, which is kept in the technical metadata.
    storage_upload_id: str | None = None
    staged_file: str | None = None
    file_name: str | None = None
    audio_key: str | None = None
    # Clip proposals only, set by the API: the transcript snapshot the AI reads (FR11).
    transcript_key: str | None = None
    # Renders only, set by the API: the original video the clip is cut from (FR17).
    source_key: str | None = None
    # Transcriptions and renders: second of the original recording where the source file starts.
    time_offset_seconds: float = Field(default=VIDEO_START_SECONDS, ge=VIDEO_START_SECONDS)
    requested_at: datetime = Field(default_factory=_utcnow)


class JobUpdateEventSchema(BaseModel):
    """Worker to API: progress, completion or failure."""

    job_id: UUID
    event_id: UUID = Field(default_factory=uuid4)
    attempt: int = Field(default=FIRST_JOB_ATTEMPT, ge=FIRST_JOB_ATTEMPT)
    step: JobStepProcessingEnum | None = None
    step_progress: float = Field(ge=PROGRESS_MIN, le=PROGRESS_MAX)
    status: JobStatusEnum
    error_code: JobErrorCodeEnum | None = None
    error_message: str | None = None
    output: dict[str, Any] | None = None
    emitted_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def _validate(self) -> JobUpdateEventSchema:
        if self.status == JobStatusEnum.FAILED and self.error_code is None:
            raise ValueError(ERROR_EVENT_CODE_REQUIRED)
        if self.status != JobStatusEnum.FAILED and self.error_code is not None:
            raise ValueError(ERROR_EVENT_CODE_NOT_ALLOWED)
        return self


class JobStatusResponseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: UUID
    project_id: UUID
    job_type: JobTypeEnum
    status: JobStatusEnum
    step: JobStepProcessingEnum | None = None
    step_progress: float = Field(default=PROGRESS_MIN, ge=PROGRESS_MIN, le=PROGRESS_MAX)
    progress: float = Field(default=PROGRESS_MIN, ge=PROGRESS_MIN, le=PROGRESS_MAX)
    attempt: int = Field(default=FIRST_JOB_ATTEMPT, ge=FIRST_JOB_ATTEMPT)
    error_code: JobErrorCodeEnum | None = None
    error_message: str | None = None
    output: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @computed_field
    @property
    def message(self) -> str | None:
        """The progress text of the current step (FR02 and FR04 outputs)."""
        if self.step is None:
            return None
        return JOB_STEP_MESSAGES.get(self.job_type, {}).get(self.step)
