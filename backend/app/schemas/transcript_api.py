from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import SEGMENT_MIN_WORDS, TRANSCRIPT_WORD_MAX_LENGTH, TRANSCRIPT_WORD_PATTERN, DiarizationStatusEnum
from app.schemas.clips import Position, Sentence, _StrictModel
from app.schemas.project import SpeakerName
from app.schemas.transcript import (
    Confidence,
    Count,
    SpeakerLabel,
    TranscriptMetadata,
    TranscriptSegment,
    TranscriptWord,
)


class TranscriptWordResponse(TranscriptWord):
    """A word as the API shows it: clips point to its position; its speaker is a label named in the speakers list."""

    position: Position


class TranscriptSegmentResponse(TranscriptSegment):
    words: list[TranscriptWordResponse] = Field(min_length=SEGMENT_MIN_WORDS)


class TranscriptSpeakerResponse(BaseModel):
    """A speaker found by diarization: words and sentences carry its label; the name is the user's, null until set."""

    model_config = ConfigDict(from_attributes=True)

    label: SpeakerLabel
    name: Optional[str]
    position: Position
    word_count: Count


class TranscriptResponse(TranscriptMetadata):

    diarization_status: DiarizationStatusEnum
    speaker_count: Count
    # Words with a lower confidence are shown for checking (FR13); LOW_CONFIDENCE_THRESHOLD in the configuration.
    low_confidence_threshold: Confidence
    speakers: list[TranscriptSpeakerResponse]
    segments: list[TranscriptSegmentResponse]
    sentences: list[Sentence]


class TranscriptWordCorrection(_StrictModel):
    """Only the text: position, times and speaker never change, because clips point to them (FR11)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(max_length=TRANSCRIPT_WORD_MAX_LENGTH, pattern=TRANSCRIPT_WORD_PATTERN)


class TranscriptSpeakerRename(_StrictModel):
    """Only the name: the label stays, because words and sentences point to it."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: SpeakerName
