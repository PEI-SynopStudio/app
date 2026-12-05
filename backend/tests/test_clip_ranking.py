from app.core.config import CLIP_MAX_PROPOSALS, ScoreCriterionEnum
from app.schemas.clips import ClipOptions, ClipProposal, SourceInterval, ValidationResult
from app.services.clips.ranking import rank_clips

OPTIONS = ClipOptions()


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
