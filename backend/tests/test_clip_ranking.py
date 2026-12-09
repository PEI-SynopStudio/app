import pytest

from app.core.config import CLIP_MAX_PROPOSALS, CLIP_SCORE_WEIGHTS, DiscardReasonEnum, ScoreCriterionEnum
from app.schemas.clips import (
    ClipOptions,
    ClipProposal,
    ClipRating,
    DiscardedCandidate,
    SentenceRange,
    SourceInterval,
    ValidationResult,
)
from app.services.clips.ranking import rank_clips

OPTIONS = ClipOptions()
TOPIC_OPTIONS = ClipOptions(topic="economy")


def interval(sentence):
    """Sentence i holds words 3i..3i+2 and plays from 10i to 10i+8."""
    return SourceInterval(
        first_sentence=sentence,
        last_sentence=sentence,
        first_word=3 * sentence,
        last_word=3 * sentence + 2,
        start=10.0 * sentence,
        end=10.0 * sentence + 8,
    )


def clip(position, *sentences, topic_position=0):
    """A validated clip that plays one sentence per number given, in that order."""
    intervals = [interval(sentence) for sentence in sentences]
    return ClipProposal(
        position=position,
        topic_position=topic_position,
        title=f"Clip {position}",
        rationale="Rationale.",
        intervals=intervals,
        duration_seconds=8.0 * len(intervals),
    )


def titles(result):
    return [item.title for item in result.clips]


def rating(position, completeness=None, rigour=None, standalone=None, topic_match=None):
    values = {
        ScoreCriterionEnum.COMPLETENESS: completeness,
        ScoreCriterionEnum.RIGOUR: rigour,
        ScoreCriterionEnum.STANDALONE: standalone,
        ScoreCriterionEnum.TOPIC_MATCH: topic_match,
    }
    return ClipRating(clip_position=position, scores={key: value for key, value in values.items() if value is not None})


def scores(result):
    return [item.score for item in result.clips]


def test_without_ratings_clips_are_in_the_order_of_the_video():
    result = rank_clips([clip(0, 7), clip(1, 2), clip(2, 4)], None, OPTIONS)

    assert titles(result) == ["Clip 1", "Clip 2", "Clip 0"]
    assert [item.position for item in result.clips] == [0, 1, 2]


def test_without_ratings_clips_have_no_score():
    scored = clip(0, 1).model_copy(update={"score": 0.5, "score_breakdown": {ScoreCriterionEnum.RIGOUR: 3}})

    result = rank_clips([scored], None, OPTIONS)

    assert (result.clips[0].score, result.clips[0].score_breakdown) == (None, None)


def test_without_ratings_every_clip_is_kept():
    result = rank_clips([clip(i, i) for i in range(CLIP_MAX_PROPOSALS + 2)], None, OPTIONS)

    assert len(result.clips) == CLIP_MAX_PROPOSALS + 2
    assert result.discarded == []


def test_a_ranked_clip_keeps_its_intervals_title_and_warnings():
    original = clip(0, 3, 5)

    ranked = rank_clips([original], None, OPTIONS).clips[0]

    assert ranked == original


def test_no_clips_give_an_empty_result():
    assert rank_clips([], None, OPTIONS) == ValidationResult(clips=[], discarded=[])


def test_the_weights_cover_every_criterion_and_sum_to_one():
    assert set(CLIP_SCORE_WEIGHTS) == set(ScoreCriterionEnum)
    assert all(weight > 0 for weight in CLIP_SCORE_WEIGHTS.values())
    assert sum(CLIP_SCORE_WEIGHTS.values()) == pytest.approx(1.0)


def test_the_best_and_worst_ratings_give_the_highest_and_lowest_score():
    result = rank_clips([clip(0, 1), clip(1, 2)], [rating(0, 5, 5, 5), rating(1, 1, 1, 1)], OPTIONS)

    assert scores(result) == [1.0, 0.0]


def test_the_score_is_the_weighted_sum_of_the_normalised_ratings():
    result = rank_clips([clip(0, 1)], [rating(0, completeness=5, rigour=3, standalone=4, topic_match=4)], TOPIC_OPTIONS)

    # 0.30 x 1 + 0.30 x 0.5 + 0.25 x 0.75 + 0.15 x 0.75
    assert result.clips[0].score == pytest.approx(0.75)
    assert result.clips[0].score_breakdown == {
        ScoreCriterionEnum.COMPLETENESS: 5,
        ScoreCriterionEnum.RIGOUR: 3,
        ScoreCriterionEnum.STANDALONE: 4,
        ScoreCriterionEnum.TOPIC_MATCH: 4,
    }


def test_topic_match_is_ignored_when_no_topic_was_asked():
    result = rank_clips([clip(0, 1)], [rating(0, completeness=5, rigour=3, standalone=4, topic_match=2)], OPTIONS)

    # (0.30 x 1 + 0.30 x 0.5 + 0.25 x 0.75) / 0.85
    assert result.clips[0].score == pytest.approx(0.75)
    assert ScoreCriterionEnum.TOPIC_MATCH not in result.clips[0].score_breakdown


def test_the_weights_are_renormalised_over_the_rated_criteria():
    result = rank_clips([clip(0, 1)], [rating(0, completeness=5, rigour=1)], OPTIONS)

    assert result.clips[0].score == pytest.approx(0.5)
    assert result.clips[0].score_breakdown == {ScoreCriterionEnum.COMPLETENESS: 5, ScoreCriterionEnum.RIGOUR: 1}


def test_clips_are_ordered_by_score_from_the_highest():
    ratings = [rating(0, 1, 1, 1), rating(1, 5, 5, 5), rating(2, 3, 3, 3)]

    result = rank_clips([clip(0, 1), clip(1, 2), clip(2, 3)], ratings, OPTIONS)

    assert titles(result) == ["Clip 1", "Clip 2", "Clip 0"]
    assert [item.position for item in result.clips] == [0, 1, 2]


def test_clips_with_the_same_score_keep_the_order_of_the_video():
    result = rank_clips([clip(0, 6), clip(1, 2)], [rating(0, 4, 4, 4), rating(1, 4, 4, 4)], OPTIONS)

    assert titles(result) == ["Clip 1", "Clip 0"]


def test_clips_without_a_rating_that_counts_go_last_in_the_order_of_the_video():
    clips = [clip(0, 1), clip(1, 2), clip(2, 3), clip(3, 4)]

    result = rank_clips(clips, [rating(0, topic_match=5), rating(3, 1, 1, 1)], OPTIONS)

    assert titles(result) == ["Clip 3", "Clip 0", "Clip 1", "Clip 2"]
    assert scores(result) == [0.0, None, None, None]
    assert [item.score_breakdown for item in result.clips[1:]] == [None, None, None]


def test_an_empty_list_of_ratings_keeps_the_video_order_without_scores():
    result = rank_clips([clip(0, 5), clip(1, 2)], [], OPTIONS)

    assert titles(result) == ["Clip 1", "Clip 0"]
    assert scores(result) == [None, None]


def test_only_the_best_ranked_clips_are_kept():
    clips = [clip(i, i) for i in range(CLIP_MAX_PROPOSALS + 2)]
    ratings = [rating(0, 1, 1, 1), rating(1, 2, 2, 2)] + [rating(i, 5, 5, 5) for i in range(2, CLIP_MAX_PROPOSALS + 2)]

    result = rank_clips(clips, ratings, OPTIONS)

    assert titles(result) == [f"Clip {i}" for i in range(2, CLIP_MAX_PROPOSALS + 2)]
    assert [item.position for item in result.clips] == list(range(CLIP_MAX_PROPOSALS))
    assert [item.ranges for item in result.discarded] == [[SentenceRange(first=1, last=1)], [SentenceRange(first=0, last=0)]]
    assert {item.reason for item in result.discarded} == {DiscardReasonEnum.BELOW_RANK}


def test_a_clip_below_the_rank_keeps_its_topic_and_the_sentence_ranges_it_plays():
    clips = [clip(i, i + 2) for i in range(CLIP_MAX_PROPOSALS)] + [clip(CLIP_MAX_PROPOSALS, 0, 30, topic_position=1)]
    ratings = [rating(i, 5, 5, 5) for i in range(CLIP_MAX_PROPOSALS)] + [rating(CLIP_MAX_PROPOSALS, 1, 1, 1)]

    result = rank_clips(clips, ratings, OPTIONS)

    assert result.discarded == [
        DiscardedCandidate(
            topic_position=1,
            ranges=[SentenceRange(first=0, last=0), SentenceRange(first=30, last=30)],
            reason=DiscardReasonEnum.BELOW_RANK,
        )
    ]


def test_clips_without_a_rating_are_the_first_to_be_left_out():
    clips = [clip(i, i) for i in range(CLIP_MAX_PROPOSALS + 1)]
    ratings = [rating(i, 1, 1, 1) for i in range(1, CLIP_MAX_PROPOSALS + 1)]

    result = rank_clips(clips, ratings, OPTIONS)

    assert "Clip 0" not in titles(result)
    assert [item.ranges for item in result.discarded] == [[SentenceRange(first=0, last=0)]]


def test_a_rating_for_a_clip_that_does_not_exist_is_rejected():
    with pytest.raises(ValueError, match="clip 3"):
        rank_clips([clip(0, 1)], [rating(3, 4, 4, 4)], OPTIONS)


def test_two_ratings_for_the_same_clip_are_rejected():
    with pytest.raises(ValueError, match="Clip 0"):
        rank_clips([clip(0, 1)], [rating(0, 4, 4, 4), rating(0, 2, 2, 2)], OPTIONS)


def test_with_a_subject_clips_rated_off_the_subject_are_discarded():
    ratings = [rating(0, 5, 5, 5, topic_match=3), rating(1, 4, 4, 4, topic_match=4), rating(2, 5, 5, 5, topic_match=1)]

    result = rank_clips([clip(0, 1), clip(1, 2), clip(2, 3)], ratings, TOPIC_OPTIONS)

    assert titles(result) == ["Clip 1"]
    assert [item.position for item in result.clips] == [0]
    assert result.discarded == [
        DiscardedCandidate(topic_position=0, ranges=[SentenceRange(first=1, last=1)], reason=DiscardReasonEnum.OFF_SUBJECT),
        DiscardedCandidate(topic_position=0, ranges=[SentenceRange(first=3, last=3)], reason=DiscardReasonEnum.OFF_SUBJECT),
    ]


def test_with_a_subject_a_clip_without_a_topic_match_is_kept():
    result = rank_clips([clip(0, 1)], [rating(0, 5, 5, 5)], TOPIC_OPTIONS)

    assert titles(result) == ["Clip 0"]
    assert result.discarded == []


def test_clips_off_the_subject_do_not_take_a_place_in_the_ranking():
    clips = [clip(i, i) for i in range(CLIP_MAX_PROPOSALS + 1)]
    ratings = [rating(0, 5, 5, 5, topic_match=1)] + [
        rating(i, 4, 4, 4, topic_match=5) for i in range(1, CLIP_MAX_PROPOSALS + 1)
    ]

    result = rank_clips(clips, ratings, TOPIC_OPTIONS)

    assert len(result.clips) == CLIP_MAX_PROPOSALS
    assert [item.reason for item in result.discarded] == [DiscardReasonEnum.OFF_SUBJECT]
