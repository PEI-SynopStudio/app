import html
import uuid
from typing import List, Sequence

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import (
    ERROR_SUBTITLE_PARTS_MISMATCH,
    MILLISECONDS_PER_SECOND,
    SECONDS_PER_HOUR,
    SECONDS_PER_MINUTE,
    SENTENCE_ABBREVIATIONS,
    SENTENCE_END_CHARACTERS,
    TRANSCRIPT_TIME_DECIMALS,
    WEBVTT_BLOCK_SEPARATOR,
    WEBVTT_CUE_MAX_CHARACTERS,
    WEBVTT_CUE_MAX_LINES,
    WEBVTT_CUE_MAX_PAUSE_SECONDS,
    WEBVTT_CUE_MAX_SECONDS,
    WEBVTT_CUE_MIN_SECONDS,
    WEBVTT_CUE_TIMING,
    WEBVTT_HEADER,
    WEBVTT_LINE_MAX_CHARACTERS,
    WEBVTT_LINE_SEPARATOR,
    WEBVTT_TIMESTAMP,
)
from app.database.models import TranscriptWord
from app.schemas.clips import SourceInterval
from app.schemas.render import RenderedPart
from app.schemas.subtitles import SubtitleCue, SubtitleWord
from app.services.clips.sentences import attaches_to_previous, join_words


# Read the words of a clip's intervals as the transcript has them now, corrections included.
# Source: MS2 FR15 (subtitles match speech verbatim), FR11 (the clip's exact intervals); T4.22.
def read_interval_words(
    db: Session, transcript_id: uuid.UUID, intervals: Sequence[SourceInterval]
) -> List[List[SubtitleWord]]:
    """`result[i]` are the words of interval i, by position, ready for build_cues."""
    query = select(TranscriptWord).where(
        TranscriptWord.transcript_id == transcript_id,
        or_(*(TranscriptWord.position.between(interval.first_word, interval.last_word) for interval in intervals)),
    )
    words = {
        word.position: SubtitleWord(
            text=word.text, start=word.start_seconds, end=word.end_seconds, speaker=word.speaker
        )
        for word in db.scalars(query)
    }
    return [
        [words[position] for position in range(interval.first_word, interval.last_word + 1)]
        for interval in intervals
    ]


# Turn the words of a rendered clip into subtitle cues timed on the clip itself, word for word.
# Source: MS2 FR15 (subtitles match speech verbatim), FR17; MS3 §1.3.4 (WebVTT); T4.22.
def build_cues(parts: Sequence[RenderedPart], words: Sequence[Sequence[SubtitleWord]]) -> List[SubtitleCue]:
    """`words[i]` are the words of the clip's interval i, which part i of the render plays.

    The text is the transcript's, never rewritten; times move from the original to the clip with the part's
    output_start, so they count from the start of the clip. A cue never spans two parts, so it never shows words
    from both sides of a cut. Lines and cues keep to WEBVTT_LINE_MAX_CHARACTERS and WEBVTT_CUE_MAX_CHARACTERS,
    except a single word longer than that, which is never cut.
    """
    if len(parts) != len(words):
        raise ValueError(ERROR_SUBTITLE_PARTS_MISMATCH.format(parts=len(parts), intervals=len(words)))
    return [cue for part, part_words in zip(parts, words) for cue in _part_cues(part, part_words)]


# Write cues as a WebVTT file; cue text is escaped, so a word never reads as markup.
# Source: MS3 §1.3.4; W3C WebVTT (cue text escapes &, < and >).
def write_webvtt(cues: Sequence[SubtitleCue]) -> str:
    blocks = [WEBVTT_HEADER] + [
        WEBVTT_LINE_SEPARATOR.join([
            WEBVTT_CUE_TIMING.format(start=_timestamp(cue.start), end=_timestamp(cue.end)),
            *(html.escape(line, quote=False) for line in cue.lines),
        ])
        for cue in cues
    ]
    return WEBVTT_BLOCK_SEPARATOR.join(blocks) + WEBVTT_LINE_SEPARATOR


def _part_cues(part: RenderedPart, words: Sequence[SubtitleWord]) -> List[SubtitleCue]:
    cues: List[SubtitleCue] = []
    lines: List[List[SubtitleWord]] = []  # the words of each line of the open cue
    previous: List[SubtitleWord] = []
    for token in _tokens(words):
        if lines and _starts_cue(lines, previous, token):
            cues.append(_cue(part, lines))
            lines = []
        if not lines:
            lines = [list(token)]
        elif _fits(lines[-1], token):
            lines[-1].extend(token)
        elif len(lines) < WEBVTT_CUE_MAX_LINES:
            lines.append(list(token))
        else:
            cues.append(_cue(part, lines))
            lines = [list(token)]
        previous = token
    if lines:
        cues.append(_cue(part, lines))
    return cues


def _tokens(words: Sequence[SubtitleWord]) -> List[List[SubtitleWord]]:
    """A word joined to the one before it ("motiva" "-nos") stays with it, so a line never breaks inside a word."""
    tokens: List[List[SubtitleWord]] = []
    for word in words:
        if tokens and attaches_to_previous(word.text):
            tokens[-1].append(word)
        else:
            tokens.append([word])
    return tokens


def _starts_cue(lines: List[List[SubtitleWord]], previous: List[SubtitleWord], token: List[SubtitleWord]) -> bool:
    first, last, word = lines[0][0], previous[-1], token[0]
    cue_text = join_words(item.text for item in [*(item for line in lines for item in line), *token])
    return (
        _ends_sentence(last.text)
        or (last.speaker is not None and word.speaker is not None and last.speaker != word.speaker)
        or word.start - last.end >= WEBVTT_CUE_MAX_PAUSE_SECONDS
        or token[-1].end - first.start > WEBVTT_CUE_MAX_SECONDS
        or len(cue_text) > WEBVTT_CUE_MAX_CHARACTERS
    )


def _ends_sentence(text: str) -> bool:
    return text.endswith(SENTENCE_END_CHARACTERS) and text.lower() not in SENTENCE_ABBREVIATIONS


def _fits(line: List[SubtitleWord], token: List[SubtitleWord]) -> bool:
    return len(join_words(word.text for word in [*line, *token])) <= WEBVTT_LINE_MAX_CHARACTERS


def _cue(part: RenderedPart, lines: List[List[SubtitleWord]]) -> SubtitleCue:
    words = [word for line in lines for word in line]
    start = _clip_time(part, words[0].start)
    end = max(_clip_time(part, words[-1].end), start + WEBVTT_CUE_MIN_SECONDS)
    return SubtitleCue(
        start=round(start, TRANSCRIPT_TIME_DECIMALS),
        end=round(end, TRANSCRIPT_TIME_DECIMALS),
        lines=[join_words(word.text for word in line) for line in lines],
    )


def _clip_time(part: RenderedPart, seconds: float) -> float:
    """A time of the original as a time of the rendered clip, inside the part."""
    return part.output_start + min(max(seconds, part.start), part.end) - part.start


def _timestamp(seconds: float) -> str:
    whole, milliseconds = divmod(round(seconds * MILLISECONDS_PER_SECOND), MILLISECONDS_PER_SECOND)
    hours, rest = divmod(whole, SECONDS_PER_HOUR)
    minutes, seconds_left = divmod(rest, SECONDS_PER_MINUTE)
    return WEBVTT_TIMESTAMP.format(hours=hours, minutes=minutes, seconds=seconds_left, milliseconds=milliseconds)