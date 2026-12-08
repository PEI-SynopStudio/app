from __future__ import annotations

from typing import Annotated, List, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.config import (
    CLIP_MAX_SECONDS,
    CLIP_MIN_SECONDS,
    ERROR_EVALUATION_CLIP_DURATION,
    ERROR_EVALUATION_CLIP_OUTSIDE,
    ERROR_EVALUATION_CLIP_OVERLAP,
    ERROR_EVALUATION_KINDS,
    ERROR_EVALUATION_RECORDING_DUPLICATE,
    ERROR_EVALUATION_RECORDING_ID_KIND,
    ERROR_EVALUATION_SPEAKER_DUPLICATE,
    ERROR_EVALUATION_SPEAKER_SILENT,
    ERROR_EVALUATION_SPEAKER_UNKNOWN,
    ERROR_EVALUATION_TIME_ORDER,
    ERROR_EVALUATION_TURN_ORDER,
    ERROR_EVALUATION_TURN_OUTSIDE,
    ERROR_EVALUATION_WINDOW_LENGTH,
    ERROR_EVALUATION_WINDOW_OUTSIDE,
    EVALUATION_CLIP_COUNT,
    EVALUATION_FORMAT_VERSION,
    EVALUATION_PERMISSION_DOCUMENT_PATTERN,
    EVALUATION_RECORDING_ID_PATTERN,
    EVALUATION_RECORDING_ID_SEPARATOR,
    EVALUATION_RECORDING_MAX_SECONDS,
    EVALUATION_RECORDING_MIN_SECONDS,
    EVALUATION_SPEAKER_LABEL_PATTERN,
    EVALUATION_TEXT_MIN_LENGTH,
    EVALUATION_TIME_TOLERANCE_SECONDS,
    EVALUATION_WINDOW_SECONDS,
    LANGUAGE_CODE_PATTERN,
    RecordingKindEnum,
)
from app.schemas.transcript import Seconds

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=EVALUATION_TEXT_MIN_LENGTH)]


class _StrictModel(BaseModel):
    """Unknown fields are refused, so a typo in a hand-written annotation is caught."""

    model_config = ConfigDict(extra="forbid")


class _Interval(_StrictModel):
    start: Seconds
    end: Seconds

    @model_validator(mode="after")
    def _check_order(self) -> _Interval:
        if self.end <= self.start:
            raise ValueError(ERROR_EVALUATION_TIME_ORDER.format(start=self.start, end=self.end))
        return self

    @property
    def seconds(self) -> float:
        return self.end - self.start


class EvaluationRecording(_StrictModel):
    id: str = Field(pattern=EVALUATION_RECORDING_ID_PATTERN)
    kind: RecordingKindEnum
    title: Text
    language: str = Field(pattern=LANGUAGE_CODE_PATTERN)
    duration_seconds: float = Field(ge=EVALUATION_RECORDING_MIN_SECONDS, le=EVALUATION_RECORDING_MAX_SECONDS)
    source: Text
    licence: Text
    permission_document: str = Field(pattern=EVALUATION_PERMISSION_DOCUMENT_PATTERN)

    @model_validator(mode="after")
    def _check_id(self) -> EvaluationRecording:
        if self.id.partition(EVALUATION_RECORDING_ID_SEPARATOR)[0] != self.kind.value:
            raise ValueError(ERROR_EVALUATION_RECORDING_ID_KIND.format(id=self.id, kind=self.kind.value))
        return self


class EvaluationSpeaker(_StrictModel):
    label: str = Field(pattern=EVALUATION_SPEAKER_LABEL_PATTERN)
    role: Optional[Text] = None


class TranscriptWindow(_Interval):
    """The stretch of the recording transcribed by hand."""

    @model_validator(mode="after")
    def _check_length(self) -> TranscriptWindow:
        if abs(self.seconds - EVALUATION_WINDOW_SECONDS) > EVALUATION_TIME_TOLERANCE_SECONDS:
            raise ValueError(
                ERROR_EVALUATION_WINDOW_LENGTH.format(seconds=self.seconds, expected=EVALUATION_WINDOW_SECONDS)
            )
        return self


class SpeakerTurn(_Interval):
    """Who speaks when, with the exact words (verbatim)."""

    speaker: str
    text: Text


class ReferenceClip(_Interval):
    """A good clip marked by a person."""

    reason: Text
    annotator: Text

    @model_validator(mode="after")
    def _check_duration(self) -> ReferenceClip:
        shortest = CLIP_MIN_SECONDS - EVALUATION_TIME_TOLERANCE_SECONDS
        longest = CLIP_MAX_SECONDS + EVALUATION_TIME_TOLERANCE_SECONDS
        if not shortest <= self.seconds <= longest:
            raise ValueError(
                ERROR_EVALUATION_CLIP_DURATION.format(
                    start=self.start, end=self.end, seconds=self.seconds, min=CLIP_MIN_SECONDS, max=CLIP_MAX_SECONDS
                )
            )
        return self


# Reference annotation of one recording
# Source: T4.26 acceptance criteria; docs/evaluation-dataset.md, section 2
class EvaluationAnnotation(_StrictModel):
    """One annotation file: the recording, its hand-made transcript window and five reference clips.

    Times are seconds from the start of the original video, as in the TranscriptDocument.
    """

    format_version: int = Field(ge=EVALUATION_FORMAT_VERSION, le=EVALUATION_FORMAT_VERSION)
    recording: EvaluationRecording
    speakers: List[EvaluationSpeaker] = Field(min_length=1)
    transcript_window: TranscriptWindow
    turns: List[SpeakerTurn] = Field(min_length=1)
    clips: List[ReferenceClip] = Field(min_length=EVALUATION_CLIP_COUNT, max_length=EVALUATION_CLIP_COUNT)

    @model_validator(mode="after")
    def _check_window(self) -> EvaluationAnnotation:
        duration = self.recording.duration_seconds
        window = self.transcript_window
        if window.end > duration:
            raise ValueError(ERROR_EVALUATION_WINDOW_OUTSIDE.format(end=window.end, duration=duration))
        for clip in self.clips:
            if clip.end > duration:
                raise ValueError(
                    ERROR_EVALUATION_CLIP_OUTSIDE.format(start=clip.start, end=clip.end, duration=duration)
                )
        return self

    @model_validator(mode="after")
    def _check_clip_overlap(self) -> EvaluationAnnotation:
        clips = sorted(self.clips, key=lambda clip: clip.start)
        for previous, clip in zip(clips, clips[1:]):
            if clip.start < previous.end:
                raise ValueError(ERROR_EVALUATION_CLIP_OVERLAP.format(start=clip.start, end=previous.end))
        return self

    @model_validator(mode="after")
    def _check_turns(self) -> EvaluationAnnotation:
        labels = [speaker.label for speaker in self.speakers]
        for label in labels:
            if labels.count(label) > 1:
                raise ValueError(ERROR_EVALUATION_SPEAKER_DUPLICATE.format(label=label))
        window = self.transcript_window
        previous_start = window.start
        for turn in self.turns:
            if turn.speaker not in labels:
                raise ValueError(ERROR_EVALUATION_SPEAKER_UNKNOWN.format(start=turn.start, label=turn.speaker))
            if turn.start < window.start or turn.end > window.end:
                raise ValueError(
                    ERROR_EVALUATION_TURN_OUTSIDE.format(
                        start=turn.start, end=turn.end, window_start=window.start, window_end=window.end
                    )
                )
            if turn.start < previous_start:
                raise ValueError(ERROR_EVALUATION_TURN_ORDER.format(start=turn.start, previous=previous_start))
            previous_start = turn.start
        speaking = {turn.speaker for turn in self.turns}
        for label in labels:
            if label not in speaking:
                raise ValueError(ERROR_EVALUATION_SPEAKER_SILENT.format(label=label))
        return self


# The whole evaluation dataset
# Source: T4.26 acceptance criteria (three recordings: a lecture, a debate, a conference)
class EvaluationDataset(_StrictModel):
    """Every annotation of the dataset: one recording of each kind, with unique ids."""

    annotations: List[EvaluationAnnotation]

    @model_validator(mode="after")
    def _check_recordings(self) -> EvaluationDataset:
        ids = [annotation.recording.id for annotation in self.annotations]
        for recording_id in ids:
            if ids.count(recording_id) > 1:
                raise ValueError(ERROR_EVALUATION_RECORDING_DUPLICATE.format(id=recording_id))
        kinds = sorted(annotation.recording.kind.value for annotation in self.annotations)
        expected = sorted(kind.value for kind in RecordingKindEnum)
        if kinds != expected:
            raise ValueError(ERROR_EVALUATION_KINDS.format(expected=", ".join(expected), found=", ".join(kinds)))
        return self
