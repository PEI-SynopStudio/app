from __future__ import annotations

from typing import Optional

from pydantic import ConfigDict, Field

from app.core.config import SEGMENT_MIN_WORDS, TRANSCRIPT_WORD_MAX_LENGTH, TRANSCRIPT_WORD_PATTERN
from app.schemas.clips import Position, Sentence, _StrictModel
from app.schemas.transcript import TranscriptMetadata, TranscriptSegment, TranscriptWord


class TranscriptWordResponse(TranscriptWord):
    """A word as the API shows it: clips point to its position; its speaker stays empty until diarization (T4.8)."""

    position: Position
    speaker: Optional[str] = None


class TranscriptSegmentResponse(TranscriptSegment):
    words: list[TranscriptWordResponse] = Field(min_length=SEGMENT_MIN_WORDS)


class TranscriptResponse(TranscriptMetadata):

    segments: list[TranscriptSegmentResponse]
    sentences: list[Sentence]


class TranscriptWordCorrection(_StrictModel):
    """Only the text: position, times and speaker never change, because clips point to them (FR11)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(max_length=TRANSCRIPT_WORD_MAX_LENGTH, pattern=TRANSCRIPT_WORD_PATTERN)
