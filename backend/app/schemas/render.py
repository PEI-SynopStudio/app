from __future__ import annotations

import uuid
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator

from app.core.config import ERROR_RENDER_PART_ORDER, AspectRatioEnum, CaptionStyle
from app.schemas.subtitles import SubtitleCue
from app.schemas.transcript import Count, Seconds


class RenderPart(BaseModel):
    """One continuous cut of the original recording, in its seconds, padding included."""

    start: Seconds
    end: Seconds

    @model_validator(mode="after")
    def _validate(self) -> RenderPart:
        if self.end <= self.start:
            raise ValueError(ERROR_RENDER_PART_ORDER.format(start=self.start, end=self.end))
        return self


class RenderedPart(RenderPart):
    output_start: Seconds  # where the part starts in the rendered clip; subtitle times build on it (T4.22)


class RenderSubtitles(BaseModel):
    """Subtitles burned into the files (FR17, T4.22 extra): the clip's cues, timed from its start, and their look."""

    style: CaptionStyle
    cues: List[SubtitleCue]


class RenderedFile(BaseModel):
    aspect_ratio: AspectRatioEnum
    key: str
    width: Count
    height: Count
    frame_rate: float
    duration_seconds: Seconds
    size_bytes: Count
    subtitles_style: Optional[CaptionStyle] = None  # burned into the file; None without subtitles


class ClipRenderOutput(BaseModel):
    """The output of the completed render job event, kept in jobs.output."""

    clip_id: uuid.UUID
    files: List[RenderedFile] = Field(min_length=1)
    parts: List[RenderedPart] = Field(min_length=1)
