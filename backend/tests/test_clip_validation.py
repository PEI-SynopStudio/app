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


def ranges_of(clip):
    return [(item.first_sentence, item.last_sentence) for item in clip.intervals]


def test_a_long_clip_loses_its_last_sentences_until_it_fits():
    result = validate(candidate((0, 5)), options=ClipOptions(min_duration_seconds=5, max_duration_seconds=20))

    clip = result.clips[0]
    assert ranges_of(clip) == [(0, 3)]
    assert clip.duration_seconds == 19.0
    assert clip.warnings == [ClipWarningEnum.DURATION_ADJUSTED]


def test_a_cut_that_removes_a_whole_range_also_removes_the_context_loss_warning():
    result = validate(candidate((0, 2), (6, 6)), options=ClipOptions(min_duration_seconds=5, max_duration_seconds=15))

    clip = result.clips[0]
    assert ranges_of(clip) == [(0, 2)]
    assert clip.warnings == [ClipWarningEnum.DURATION_ADJUSTED]


def test_a_single_sentence_above_the_maximum_is_discarded_as_too_long():
    items = [Sentence(index=0, first_word=0, last_word=9, start=0.0, end=12.0, text="A long sentence.")]

    result = validate_candidates(
        [candidate((0, 0))], items, [topic(0, 0, 0, items)], ClipOptions(min_duration_seconds=5, max_duration_seconds=10)
    )

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.TOO_LONG]


def test_a_short_clip_gains_the_sentences_after_it():
    result = validate(candidate((2, 2)), options=ClipOptions(min_duration_seconds=10, max_duration_seconds=20))

    clip = result.clips[0]
    assert ranges_of(clip) == [(2, 4)]
    assert clip.duration_seconds == 14.0
    assert clip.warnings == [ClipWarningEnum.DURATION_ADJUSTED]


def test_a_short_clip_at_the_end_of_its_topic_gains_the_sentences_before_it():
    result = validate(candidate((9, 9)), options=ClipOptions(min_duration_seconds=10, max_duration_seconds=20))

    assert ranges_of(result.clips[0]) == [(7, 9)]


def test_a_short_clip_never_grows_above_the_maximum():
    result = validate(candidate((2, 2)), options=ClipOptions(min_duration_seconds=10, max_duration_seconds=12))

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.TOO_SHORT]


def test_a_short_clip_never_grows_into_another_topic():
    topics = [topic(0, 0, 1, SENTENCES), topic(1, 2, 19, SENTENCES)]

    result = validate_candidates(
        [candidate((0, 0))], SENTENCES, topics, ClipOptions(min_duration_seconds=15, max_duration_seconds=30)
    )

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.TOO_SHORT]


def test_quotes_found_in_the_clip_text_are_accepted():
    result = validate(candidate((2, 4), title="Why “SENTENCE   3.”", rationale='It says «sentence 4» and "Sentence 2".'))

    assert result.discarded == []
    assert len(result.clips) == 1


@pytest.mark.parametrize("quote", ['"Sentence 7"', "“Sentence 7”", "«Sentence 7»"])
def test_a_quote_that_is_not_in_the_clip_text_is_discarded_as_fabricated(quote):
    result = validate(candidate((2, 4), rationale=f"It says {quote}."))

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.FABRICATED_QUOTE]
    assert result.clips == []


def test_a_fabricated_quote_in_the_title_is_discarded():
    result = validate(candidate((2, 4), title="«Sentence 9»"))

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.FABRICATED_QUOTE]


def test_punctuation_inside_a_quote_must_match_the_speech():
    result = validate(candidate((2, 4), rationale='It says "Sentence 3 Sentence 4".'))

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.FABRICATED_QUOTE]


def test_a_quote_from_a_sentence_cut_to_fit_the_maximum_is_fabricated():
    result = validate(
        candidate((0, 5), rationale='It ends with "Sentence 5".'),
        options=ClipOptions(min_duration_seconds=5, max_duration_seconds=20),
    )

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.FABRICATED_QUOTE]


def test_quotes_are_checked_against_the_accented_transcript_text():
    document = TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes())
    items = build_sentences(document)

    result = validate_candidates(
        [candidate((3, 7), title="«A inflação foi mais baixa»")], items, [topic(0, 0, len(items) - 1, items)], OPTIONS
    )

    assert result.discarded == []
    assert len(result.clips) == 1



def test_a_quote_with_a_hyphenated_word_split_across_sentences_is_found():
    items = [
        Sentence(index=0, first_word=0, last_word=1, start=0.0, end=4.0, text="Isto motiva"),
        Sentence(index=1, first_word=2, last_word=4, start=4.0, end=8.0, text="-nos a todos."),
    ]

    result = validate_candidates(
        [candidate((0, 1), title="«motiva-nos a todos»")], items, [topic(0, 0, 1, items)], OPTIONS
    )

    assert result.discarded == []
    assert len(result.clips) == 1


def test_a_candidate_that_mostly_repeats_an_accepted_clip_is_discarded_as_duplicate():
    result = validate(candidate((0, 8)), candidate((1, 9)))  # 39 of 44 s shared: 0.89

    assert [(item.ranges, item.reason) for item in result.discarded] == [
        ([SentenceRange(first=1, last=9)], DiscardReasonEnum.DUPLICATE)
    ]
    assert first_sentences(result) == [[0]]


def test_candidates_below_the_overlap_threshold_are_both_kept():
    result = validate(candidate((2, 6)), candidate((3, 7)))  # 19 of 24 s shared: 0.79

    assert result.discarded == []
    assert first_sentences(result) == [[2], [3]]


def test_an_overlap_exactly_at_the_threshold_is_a_duplicate():
    result = validate(
        candidate((0, 0), (2, 2), (4, 4), (6, 6), (8, 8)),
        candidate((0, 0), (2, 2), (4, 4), (6, 6), (9, 9)),  # 16 of 20 s shared: 0.8
    )

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.DUPLICATE]


def test_a_clip_inside_a_longer_accepted_clip_is_a_duplicate():
    result = validate(candidate((0, 9)), candidate((3, 4)))  # the shorter clip is fully shared

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.DUPLICATE]
    assert ranges_of(result.clips[0]) == [(0, 9)]


def test_the_first_candidate_of_the_reply_is_the_one_kept():
    result = validate(candidate((1, 9)), candidate((0, 8)))

    assert ranges_of(result.clips[0]) == [(1, 9)]
    assert result.discarded[0].ranges == [SentenceRange(first=0, last=8)]


def test_a_candidate_discarded_for_a_fabricated_quote_does_not_block_the_same_clip():
    result = validate(candidate((2, 4), rationale='It says "Sentence 9".'), candidate((2, 4)))

    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.FABRICATED_QUOTE]
    assert first_sentences(result) == [[2]]
