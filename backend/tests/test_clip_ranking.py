import pytest

from app.core.config import CLIP_MAX_PROPOSALS, CLIP_SCORE_WEIGHTS, ScoreCriterionEnum
from app.schemas.clips import ClipOptions, ClipProposal, ClipRating, SourceInterval, ValidationResult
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
    result = rank_clips([clip(0, 1), clip(1, 2)], [rating(0, 5, 5, 5, 5), rating(1, 1, 1, 1, 1)], TOPIC_OPTIONS)

    assert scores(result) == [1.0, 0.0]


def test_the_score_is_the_weighted_sum_of_the_normalised_ratings():
    result = rank_clips([clip(0, 1)], [rating(0, completeness=5, rigour=3, standalone=4, topic_match=2)], TOPIC_OPTIONS)

    # 0.30 x 1 + 0.30 x 0.5 + 0.25 x 0.75 + 0.15 x 0.25
    assert result.clips[0].score == pytest.approx(0.675)
    assert result.clips[0].score_breakdown == {
        ScoreCriterionEnum.COMPLETENESS: 5,
        ScoreCriterionEnum.RIGOUR: 3,
        ScoreCriterionEnum.STANDALONE: 4,
        ScoreCriterionEnum.TOPIC_MATCH: 2,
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
