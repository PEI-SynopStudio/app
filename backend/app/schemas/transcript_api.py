from __future__ import annotations

from typing import Optional

from pydantic import Field

from app.core.config import SEGMENT_MIN_WORDS
from app.schemas.clips import Position, Sentence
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
