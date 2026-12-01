import re
from typing import Dict, List, Optional, Sequence, Union

from app.core.config import (
    CLIP_DUPLICATE_OVERLAP_RATIO,
    ERROR_CLIP_SENTENCE_UNKNOWN,
    ERROR_CLIP_TOPIC_UNKNOWN,
    FIRST_POSITION,
    QUOTE_EDGE_PUNCTUATION_PATTERN,
    QUOTE_PATTERNS,
    SENTENCE_WORD_SEPARATOR,
    TEXT_WHITESPACE_PATTERN,
    TEXT_WHITESPACE_REPLACEMENT,
    TRANSCRIPT_TIME_DECIMALS,
    ClipWarningEnum,
    DiscardReasonEnum,
)
from app.schemas.clips import (
    ClipCandidate,
    ClipOptions,
    ClipProposal,
    DiscardedCandidate,
    Sentence,
    SentenceRange,
    SourceInterval,
    Topic,
    ValidationResult,
)

_QUOTES = tuple(re.compile(pattern) for pattern in QUOTE_PATTERNS)
_QUOTE_EDGES = re.compile(QUOTE_EDGE_PUNCTUATION_PATTERN)
_WHITESPACE = re.compile(TEXT_WHITESPACE_PATTERN)


# Turns the LLM's clip candidates into clips with exact source intervals, or discards them with a reason.
# Source: docs/llm-contract.md section 9 (FR11, FR15, NFR Accuracy).
def validate_candidates(
    candidates: Sequence[ClipCandidate],
    sentences: Sequence[Sentence],
    topics: Sequence[Topic],
    options: ClipOptions,
) -> ValidationResult:
    """Deterministic, no LLM. Candidates are checked in topic order, then in reply order, and the first rule that
    fails discards the candidate with its reason and the ranges the model gave.

    Accepted clips start and end on sentence boundaries and get their position in the order of their start.
    Raises ValueError when a candidate refers to a topic that is not in topics.
    """
    by_position = {topic.position: topic for topic in topics}
    clips: List[ClipProposal] = []
    discarded: List[DiscardedCandidate] = []
    for candidate in sorted(candidates, key=lambda item: item.topic_position):
        outcome = _check(candidate, sentences, _topic_of(candidate, by_position), options)
        if isinstance(outcome, ClipProposal) and _is_duplicate(outcome, clips):
            outcome = DiscardReasonEnum.DUPLICATE
        if isinstance(outcome, DiscardReasonEnum):
            discarded.append(
                DiscardedCandidate(topic_position=candidate.topic_position, ranges=list(candidate.ranges), reason=outcome)
            )
        else:
            clips.append(outcome)
    ordered = sorted(clips, key=lambda clip: clip.intervals[0].start)
    return ValidationResult(
        clips=[clip.model_copy(update={"position": position}) for position, clip in enumerate(ordered, FIRST_POSITION)],
        discarded=discarded,
    )


# One SourceInterval per sentence range, in the given order, with the exact times of its first and last word.
# Source: docs/llm-contract.md section 9, rule 8 (FR11); reused by the clip editor (T4.19).
def build_intervals(ranges: Sequence[SentenceRange], sentences: Sequence[Sentence]) -> List[SourceInterval]:
    """No padding and no reordering: a clip plays its intervals in list order, and reordering is a human edit (FR12).

    Raises ValueError when a range refers to a sentence that does not exist.
    """
    intervals: List[SourceInterval] = []
    for item in ranges:
        if item.last >= len(sentences):
            raise ValueError(ERROR_CLIP_SENTENCE_UNKNOWN.format(index=item.last, count=len(sentences)))
        first, last = sentences[item.first], sentences[item.last]
        intervals.append(
            SourceInterval(
                first_sentence=item.first,
                last_sentence=item.last,
                first_word=first.first_word,
                last_word=last.last_word,
                start=first.start,
                end=last.end,
            )
        )
    return intervals


def _check(
    candidate: ClipCandidate, sentences: Sequence[Sentence], topic: Topic, options: ClipOptions
) -> Union[ClipProposal, DiscardReasonEnum]:
    """The clip a candidate becomes, or the reason of the first rule it fails."""
    if _has_unknown_sentence(candidate.ranges, sentences, topic):
        return DiscardReasonEnum.UNKNOWN_SENTENCE
    ranges = _normalise(candidate.ranges)
    fitted = _lengthen(_shorten(ranges, sentences, options), sentences, topic, options)
    duration = _duration(fitted, sentences)
    if duration > options.max_duration_seconds:
        return DiscardReasonEnum.TOO_LONG
    if duration < options.min_duration_seconds:
        return DiscardReasonEnum.TOO_SHORT
    if not _quotes_found(candidate, _text(fitted, sentences)):
        return DiscardReasonEnum.FABRICATED_QUOTE
    warnings: List[ClipWarningEnum] = []
    if fitted != ranges:
        warnings.append(ClipWarningEnum.DURATION_ADJUSTED)
    if len(fitted) > 1:
        warnings.append(ClipWarningEnum.CONTEXT_LOSS)
    return ClipProposal(
        position=FIRST_POSITION,  # set once every clip is known
        topic_position=candidate.topic_position,
        title=candidate.title,
        rationale=candidate.rationale,
        intervals=build_intervals(fitted, sentences),
        duration_seconds=duration,
        warnings=warnings,
    )


def _topic_of(candidate: ClipCandidate, topics: Dict[int, Topic]) -> Topic:
    """The topic the candidate was proposed for; propose_candidates always sets a known one."""
    topic = topics.get(candidate.topic_position)
    if topic is None:
        raise ValueError(ERROR_CLIP_TOPIC_UNKNOWN.format(position=candidate.topic_position))
    return topic


def _has_unknown_sentence(ranges: Sequence[SentenceRange], sentences: Sequence[Sentence], topic: Topic) -> bool:
    """True when a range leaves the transcript or the candidate's topic: the model only saw that topic's sentences."""
    last = min(len(sentences) - 1, topic.last_sentence)
    return any(item.first < topic.first_sentence or item.last > last for item in ranges)


def _normalise(ranges: Sequence[SentenceRange]) -> List[SentenceRange]:
    """Sorted by first sentence, with ranges that overlap or touch joined: AI clips play in the original order."""
    joined: List[SentenceRange] = []
    for item in sorted(ranges, key=lambda current: current.first):
        if joined and item.first <= joined[-1].last + 1:
            joined[-1] = SentenceRange(first=joined[-1].first, last=max(joined[-1].last, item.last))
        else:
            joined.append(item)
    return joined


def _shorten(ranges: List[SentenceRange], sentences: Sequence[Sentence], options: ClipOptions) -> List[SentenceRange]:
    """Removes the last sentence while the clip is above the maximum and has more than one; empty ranges go."""
    shortened = list(ranges)
    while _duration(shortened, sentences) > options.max_duration_seconds and _sentence_count(shortened) > 1:
        last = shortened.pop()
        if last.last > last.first:
            shortened.append(SentenceRange(first=last.first, last=last.last - 1))
    return shortened


def _lengthen(
    ranges: List[SentenceRange], sentences: Sequence[Sentence], topic: Topic, options: ClipOptions
) -> List[SentenceRange]:
    """Adds whole sentences while the clip is below the minimum and one more still fits."""
    lengthened = ranges
    while _duration(lengthened, sentences) < options.min_duration_seconds:
        widened = _widened(lengthened, sentences, topic, options)
        if widened is None:
            break
        lengthened = widened
    return lengthened


def _widened(
    ranges: List[SentenceRange], sentences: Sequence[Sentence], topic: Topic, options: ClipOptions
) -> Optional[List[SentenceRange]]:
    """The clip with the sentence after its end, or else the one before its start, when that sentence is in the
    topic and the clip stays within the maximum; None when neither fits."""
    first, last = ranges[0], ranges[-1]
    choices: List[List[SentenceRange]] = []
    if last.last < topic.last_sentence:
        choices.append(ranges[:-1] + [SentenceRange(first=last.first, last=last.last + 1)])
    if first.first > topic.first_sentence:
        choices.append([SentenceRange(first=first.first - 1, last=first.last)] + ranges[1:])
    return next((choice for choice in choices if _duration(choice, sentences) <= options.max_duration_seconds), None)


def _sentence_count(ranges: Sequence[SentenceRange]) -> int:
    return sum(item.last - item.first + 1 for item in ranges)


def _text(ranges: Sequence[SentenceRange], sentences: Sequence[Sentence]) -> str:
    """The words the clip plays, in play order."""
    return SENTENCE_WORD_SEPARATOR.join(
        sentences[index].text for item in ranges for index in range(item.first, item.last + 1)
    )


def _quotes_found(candidate: ClipCandidate, text: str) -> bool:
    """True when every quoted fragment of the title and the rationale is in the clip's own words (FR15)."""
    spoken = _normalise_text(text)
    return all(
        _QUOTE_EDGES.sub("", _normalise_text(fragment)) in spoken
        for source in (candidate.title, candidate.rationale)
        for pattern in _QUOTES
        for fragment in pattern.findall(source)
    )


def _normalise_text(text: str) -> str:
    """Lower case, with every run of whitespace turned into one space."""
    return _WHITESPACE.sub(TEXT_WHITESPACE_REPLACEMENT, text).lower()


def _duration(ranges: Sequence[SentenceRange], sentences: Sequence[Sentence]) -> float:
    """Seconds the clip plays: the pauses between its ranges are not part of it."""
    return round(sum(sentences[item.last].end - sentences[item.first].start for item in ranges), TRANSCRIPT_TIME_DECIMALS)


def _is_duplicate(clip: ClipProposal, accepted: Sequence[ClipProposal]) -> bool:
    """True when the clip shares at least CLIP_DUPLICATE_OVERLAP_RATIO of the shorter clip with an accepted one."""
    return any(_overlap_ratio(clip, other) >= CLIP_DUPLICATE_OVERLAP_RATIO for other in accepted)


def _overlap_ratio(clip: ClipProposal, other: ClipProposal) -> float:
    """Seconds both clips play, divided by the duration of the shorter one."""
    shared = sum(
        max(0.0, min(mine.end, theirs.end) - max(mine.start, theirs.start))
        for mine in clip.intervals
        for theirs in other.intervals
    )
    return round(shared, TRANSCRIPT_TIME_DECIMALS) / min(clip.duration_seconds, other.duration_seconds)
