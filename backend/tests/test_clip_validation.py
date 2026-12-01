from pathlib import Path

import pytest

from app.core.config import ClipWarningEnum, DiscardReasonEnum
from app.schemas.clips import ClipCandidate, ClipOptions, Sentence, SentenceRange, SourceInterval, Topic
from app.schemas.transcript import TranscriptDocument
from app.services.clips.sentences import build_sentences
from app.services.clips.validation import build_intervals, validate_candidates

SHORT_TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
OPTIONS = ClipOptions(min_duration_seconds=5, max_duration_seconds=180)


def sentences(count):
    """Sentences of 4 s with 1 s pauses: sentence i holds words 3i..3i+2 and plays from 5i to 5i+4."""
    return [
        Sentence(index=i, first_word=3 * i, last_word=3 * i + 2, start=5.0 * i, end=5.0 * i + 4, text=f"Sentence {i}.")
        for i in range(count)
    ]


def topic(position, first, last, items):
    return Topic(
        position=position,
        first_sentence=first,
        last_sentence=last,
        first_word=items[first].first_word,
        last_word=items[last].last_word,
        start=items[first].start,
        end=items[last].end,
        title=f"Topic {position}",
        summary="Summary.",
    )


SENTENCES = sentences(20)
TOPICS = [topic(0, 0, 9, SENTENCES), topic(1, 10, 19, SENTENCES)]


def candidate(*ranges, topic_position=0, title="Title", rationale="Rationale."):
    return ClipCandidate(
        topic_position=topic_position,
        ranges=[SentenceRange(first=first, last=last) for first, last in ranges],
        title=title,
        rationale=rationale,
    )


def validate(*candidates, options=OPTIONS):
    return validate_candidates(candidates, SENTENCES, TOPICS, options)


def first_sentences(result):
    return [[interval.first_sentence for interval in clip.intervals] for clip in result.clips]


def test_a_candidate_with_a_sentence_outside_the_transcript_is_discarded():
    result = validate(candidate((18, 20), topic_position=1), candidate((2, 4)))

    assert [(item.topic_position, item.reason) for item in result.discarded] == [(1, DiscardReasonEnum.UNKNOWN_SENTENCE)]
    assert first_sentences(result) == [[2]]


def test_a_candidate_with_a_sentence_outside_its_topic_is_discarded():
    result = validate(candidate((8, 11)), candidate((12, 13), topic_position=1))

    assert [(item.topic_position, item.reason) for item in result.discarded] == [(0, DiscardReasonEnum.UNKNOWN_SENTENCE)]
    assert first_sentences(result) == [[12]]


def test_a_discarded_candidate_keeps_the_ranges_the_model_gave():
    result = validate(candidate((5, 6), (3, 25)))

    assert result.discarded[0].ranges == [SentenceRange(first=5, last=6), SentenceRange(first=3, last=25)]


def test_ranges_are_sorted_and_joined_when_they_overlap_or_touch():
    result = validate(candidate((5, 6), (2, 3), (3, 4)))

    assert [(item.first_sentence, item.last_sentence) for item in result.clips[0].intervals] == [(2, 6)]
    assert result.clips[0].duration_seconds == 24.0
    assert result.clips[0].warnings == []


def test_separate_ranges_play_in_the_original_order_with_a_context_loss_warning():
    result = validate(candidate((6, 7), (2, 3)))

    clip = result.clips[0]
    assert [(item.first_sentence, item.last_sentence) for item in clip.intervals] == [(2, 3), (6, 7)]
    assert clip.duration_seconds == 18.0  # the pause between the ranges is not played
    assert clip.warnings == [ClipWarningEnum.CONTEXT_LOSS]


def test_a_clip_keeps_its_topic_title_rationale_and_exact_interval():
    result = validate(candidate((12, 14), topic_position=1, title="A title", rationale="A rationale."))

    clip = result.clips[0]
    assert (clip.topic_position, clip.title, clip.rationale, clip.score) == (1, "A title", "A rationale.", None)
    assert clip.intervals == [
        SourceInterval(first_sentence=12, last_sentence=14, first_word=36, last_word=44, start=60.0, end=74.0)
    ]
    assert clip.duration_seconds == 14.0


def test_interval_times_are_the_times_of_the_transcript_words():
    document = TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes())
    words = [word for segment in document.segments for word in segment.words]
    items = build_sentences(document)

    result = validate_candidates([candidate((3, 7))], items, [topic(0, 0, len(items) - 1, items)], OPTIONS)

    interval = result.clips[0].intervals[0]
    assert abs(interval.start - words[interval.first_word].start) <= 0.1  # NFR Accuracy: ±100 ms
    assert abs(interval.end - words[interval.last_word].end) <= 0.1
    assert (interval.start, interval.end) == (words[interval.first_word].start, words[interval.last_word].end)


def test_clips_are_numbered_in_the_order_of_their_start():
    result = validate(candidate((12, 13), topic_position=1), candidate((6, 7)), candidate((1, 2)))

    assert [(clip.position, clip.intervals[0].first_sentence) for clip in result.clips] == [(0, 1), (1, 6), (2, 12)]


def test_build_intervals_keeps_the_given_order():
    intervals = build_intervals([SentenceRange(first=6, last=7), SentenceRange(first=1, last=2)], SENTENCES)

    assert [item.first_sentence for item in intervals] == [6, 1]


def test_build_intervals_rejects_a_sentence_that_does_not_exist():
    with pytest.raises(ValueError):
        build_intervals([SentenceRange(first=18, last=20)], SENTENCES)


def test_a_candidate_for_an_unknown_topic_is_rejected():
    with pytest.raises(ValueError):
        validate(candidate((1, 2), topic_position=5))


def test_no_candidates_give_an_empty_result():
    result = validate()

    assert (result.clips, result.discarded) == ([], [])
