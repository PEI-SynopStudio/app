import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, List, Optional, Sequence

from app.core.config import (
    FIRST_POSITION,
    PROMPT_SENTENCE_LINE,
    PROMPT_SENTENCE_LINE_NO_SPEAKER,
    PROMPT_SENTENCE_MIN_DURATION_SECONDS,
    PROMPT_SENTENCE_SEPARATOR,
    PROMPT_TIMECODE_FORMAT,
    PROMPT_TIMECODE_FORMAT_HOURS,
    SENTENCE_ABBREVIATIONS,
    SENTENCE_END_CHARACTERS,
    SENTENCE_MAX_PAUSE_SECONDS,
    SENTENCE_MAX_SECONDS,
    SENTENCE_MAX_WORDS,
    SENTENCE_WORD_SEPARATOR,
    SEXAGESIMAL_BASE,
    TRANSCRIPT_TIME_DECIMALS,
    WORD_ATTACHED_GAP_PATTERN,
    WORD_ATTACHED_GAP_REPLACEMENT,
)
from app.schemas.clips import Sentence
from app.schemas.transcript import TranscriptDocument, TranscriptWord

_ATTACHED_GAP = re.compile(WORD_ATTACHED_GAP_PATTERN)


def build_sentences(document: TranscriptDocument) -> List[Sentence]:
    words = [word for segment in document.segments for word in segment.words]
    sentences: List[Sentence] = []
    first = FIRST_POSITION
    for position, word in enumerate(words):
        following: Optional[TranscriptWord] = words[position + 1] if position + 1 < len(words) else None
        if following is None or _ends_sentence(words[first], word, following, position - first + 1):
            sentences.append(_sentence(len(sentences), words, first, position))
            first = position + 1
    return sentences


def format_sentences(sentences: Sequence[Sentence]) -> str:
    return PROMPT_SENTENCE_SEPARATOR.join(_line(sentence) for sentence in sentences)


# Join transcript words into text, keeping hyphenated words whole ("motiva" + "-nos" → "motiva-nos").
# Source: docs/llm-contract.md section 5.1 (Sentence.text).
def join_words(words: Iterable[str]) -> str:
    """The words joined with SENTENCE_WORD_SEPARATOR, except before a word that starts with a hyphen and a letter.

    Whisper splits enclitics and hyphenated compounds into words of their own ("-nos", "-a", "-dia").
    A lone "-" (a dash between words) and a negative number ("-5") keep their separator.
    """
    return _ATTACHED_GAP.sub(WORD_ATTACHED_GAP_REPLACEMENT, SENTENCE_WORD_SEPARATOR.join(words))


def attaches_to_previous(word: str) -> bool:
    """Whether join_words writes the word right after the previous one, with no separator ("-nos" after "motiva")."""
    return _ATTACHED_GAP.match(SENTENCE_WORD_SEPARATOR + word) is not None


def _ends_sentence(first: TranscriptWord, word: TranscriptWord, following: TranscriptWord, word_count: int) -> bool:
    return (
        (word.text.endswith(SENTENCE_END_CHARACTERS) and word.text.lower() not in SENTENCE_ABBREVIATIONS)
        or _elapsed(word.end, following.start) >= SENTENCE_MAX_PAUSE_SECONDS
        or word_count >= SENTENCE_MAX_WORDS
        or _elapsed(first.start, word.end) >= SENTENCE_MAX_SECONDS
        or (word.speaker is not None and following.speaker is not None and word.speaker != following.speaker)
    )


def _sentence(index: int, words: Sequence[TranscriptWord], first: int, last: int) -> Sentence:
    return Sentence(
        index=index,
        first_word=first,
        last_word=last,
        start=words[first].start,
        end=words[last].end,
        speaker=next((word.speaker for word in words[first : last + 1] if word.speaker is not None), None),
        text=join_words(word.text for word in words[first : last + 1]),
    )


def _line(sentence: Sentence) -> str:
    template = PROMPT_SENTENCE_LINE if sentence.speaker else PROMPT_SENTENCE_LINE_NO_SPEAKER
    return template.format(
        index=sentence.index,
        start=_timecode(sentence.start),
        duration=_duration(sentence),
        speaker=sentence.speaker,
        text=sentence.text,
    )


def _timecode(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), SEXAGESIMAL_BASE)
    hours, minutes = divmod(minutes, SEXAGESIMAL_BASE)
    if hours:
        return PROMPT_TIMECODE_FORMAT_HOURS.format(hours=hours, minutes=minutes, seconds=seconds)
    return PROMPT_TIMECODE_FORMAT.format(minutes=minutes, seconds=seconds)


def _duration(sentence: Sentence) -> int:
    seconds = Decimal(str(_elapsed(sentence.start, sentence.end))).to_integral_value(rounding=ROUND_HALF_UP)
    return max(int(seconds), PROMPT_SENTENCE_MIN_DURATION_SECONDS)


def _elapsed(start: float, end: float) -> float:
    return round(end - start, TRANSCRIPT_TIME_DECIMALS)