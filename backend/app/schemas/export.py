from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.config import EXPORT_METADATA_VERSION, AspectRatioEnum, LicenseType
from app.schemas.clips import SourceInterval
from app.schemas.transcript import Count, Seconds


class ExportSource(BaseModel):
    """The original recording and its rights (FR01); the export keeps the link to the original (MS3 §1.4.1)."""

    project_id: uuid.UUID
    title: str
    author: str
    speakers: List[str]
    recording_date: date
    license_type: LicenseType
    copyright_notice: str
    language: str  # of the transcript, as the speech model detected it


class ExportInterval(SourceInterval):
    """A part of the original in the clip (FR11): start and end in seconds of the original, video_start and
    video_end where it plays in the exported MP4 files."""

    text: str  # what is said, word for word from the transcript (FR15)
    video_start: Seconds
    video_end: Seconds


class ExportAIMarking(BaseModel):
    """Machine-readable AI marking (FR16, EU AI Act Art. 50): which fields the AI wrote, and with what."""

    ai_generated: bool
    generated_fields: List[str]
    provider: str
    model: str
    prompt_versions: Dict[str, str]


class ExportVideo(BaseModel):
    aspect_ratio: AspectRatioEnum
    file_name: str
    width: Count
    height: Count
    frame_rate: float
    duration_seconds: Seconds


class ClipExportMetadata(BaseModel):
    """Content of metadata.json, exported with the clip's video files (FR19)."""

    version: int = EXPORT_METADATA_VERSION
    clip_id: uuid.UUID
    number: int  # the clip's number in the file names
    title: str
    rationale: str
    duration_seconds: Seconds
    approved_at: Optional[datetime]  # the explicit human approval (FR15)
    rendered_at: datetime
    source: ExportSource
    intervals: List[ExportInterval] = Field(min_length=1)
    ai: ExportAIMarking
    videos: List[ExportVideo] = Field(min_length=1)
    subtitles_file: str  # the WebVTT exported with the videos