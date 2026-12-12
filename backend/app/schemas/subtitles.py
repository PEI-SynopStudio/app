from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.transcript import Seconds, SpeakerLabel


class SubtitleWord(BaseModel):
    """A word of the clip as the transcript has it now (corrections included), in seconds of the original."""

    text: str
    start: Seconds
    end: Seconds
    speaker: Optional[SpeakerLabel] = None


class SubtitleCue(BaseModel):
    """One WebVTT cue, in seconds of the rendered clip."""

    start: Seconds
    end: Seconds
    lines: List[str] = Field(min_length=1)