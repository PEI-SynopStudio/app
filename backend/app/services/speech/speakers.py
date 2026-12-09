from collections import defaultdict
from operator import itemgetter
from typing import Dict, List, Optional, Sequence, Tuple

from app.core.config import (
    DIARIZATION_MAX_GAP_SECONDS,
    FIRST_POSITION,
    FIRST_SPEAKER_NUMBER,
    SPEAKER_LABEL_FORMAT,
    TRANSCRIPT_TIME_DECIMALS,
)
from app.schemas.transcript import SpeakerTurn, TranscriptDocument, TranscriptWord


def normalize_labels(turns: Sequence[SpeakerTurn]) -> List[SpeakerTurn]:
    ordered = sorted(turns, key=_time)
    labels: Dict[str, str] = {}
    for turn in ordered:
        if turn.speaker not in labels:
            labels[turn.speaker] = SPEAKER_LABEL_FORMAT.format(number=FIRST_SPEAKER_NUMBER + len(labels))
    return [turn.model_copy(update={"speaker": labels[turn.speaker]}) for turn in ordered]


def assign_speakers(document: TranscriptDocument, turns: Sequence[SpeakerTurn]) -> TranscriptDocument:
    ordered = sorted(turns, key=_time)
    first = FIRST_POSITION
    segments = []
    for segment in document.segments:
        words = []
        for word in segment.words:
            while first < len(ordered) and ordered[first].end < word.start - DIARIZATION_MAX_GAP_SECONDS:
                first += 1
            last = first
            while last < len(ordered) and ordered[last].start <= word.end + DIARIZATION_MAX_GAP_SECONDS:
                last += 1
            words.append(word.model_copy(update={"speaker": _speaker(word, ordered[first:last])}))
        segments.append(segment.model_copy(update={"words": words}))
    return document.model_copy(update={"segments": segments})


def _speaker(word: TranscriptWord, nearby: Sequence[SpeakerTurn]) -> Optional[str]:
    overlaps: Dict[str, float] = defaultdict(float)
    for turn in nearby:
        overlap = _seconds(min(word.end, turn.end) - max(word.start, turn.start))
        if overlap > 0:
            overlaps[turn.speaker] = _seconds(overlaps[turn.speaker] + overlap)
    if overlaps:
        best = max(overlaps.values())
        return next(turn.speaker for turn in nearby if overlaps.get(turn.speaker) == best)
    distances: List[Tuple[float, SpeakerTurn]] = [
        (_seconds(max(turn.start - word.end, word.start - turn.end, 0.0)), turn) for turn in nearby
    ]
    close = [item for item in distances if item[0] <= DIARIZATION_MAX_GAP_SECONDS]
    return min(close, key=itemgetter(0))[1].speaker if close else None


def _time(turn: SpeakerTurn) -> Tuple[float, float]:
    return turn.start, turn.end


def _seconds(value: float) -> float:
    return round(value, TRANSCRIPT_TIME_DECIMALS)
