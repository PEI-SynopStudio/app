from typing import Dict, List, Optional, Sequence, Tuple

from app.core.config import (
    CLIP_SCORE_DECIMALS,
    CLIP_SCORE_WEIGHTS,
    FIRST_POSITION,
    RATING_MAX,
    RATING_MIN,
    ScoreCriterionEnum,
)
from app.schemas.clips import ClipOptions, ClipProposal, ClipRating, ValidationResult


# Orders validated clips by their LLM ratings and keeps the best CLIP_MAX_PROPOSALS.
# Source: docs/llm-contract.md section 10 (T4.15; FR10: relevance before engagement).
def rank_clips(
    clips: Sequence[ClipProposal], ratings: Optional[Sequence[ClipRating]], options: ClipOptions
) -> ValidationResult:
    """Deterministic, no LLM. Without ratings (ranking off) every clip is kept in video order, with no score.

    With ratings, a clip's score is the weighted mean of its ratings over the criteria that count: those of
    CLIP_SCORE_WEIGHTS, without topic_match when the user asked for no topic. Clips are ordered by score, highest
    first, then by their start in the video; clips with no rating that counts go last, in video order.
    Clips get their position again from 0, in the order shown to the user.
    """
    in_video_order = sorted(clips, key=_start)
    if ratings is None:
        return ValidationResult(clips=_numbered([_unscored(clip) for clip in in_video_order]), discarded=[])
    scores = {rating.clip_position: rating.scores for rating in ratings}
    criteria = _criteria(options)
    scored = [_scored(clip, scores.get(clip.position, {}), criteria) for clip in in_video_order]
    return ValidationResult(clips=_numbered(sorted(scored, key=_rank_key)), discarded=[])


def _criteria(options: ClipOptions) -> Tuple[ScoreCriterionEnum, ...]:
    """The criteria that count in the score: topic_match only when the user asked for a topic."""
    return tuple(
        criterion for criterion in CLIP_SCORE_WEIGHTS if criterion is not ScoreCriterionEnum.TOPIC_MATCH or options.topic
    )


def _scored(
    clip: ClipProposal, scores: Dict[ScoreCriterionEnum, int], criteria: Sequence[ScoreCriterionEnum]
) -> ClipProposal:
    """The clip with its score and the ratings behind it, or with no score when none of its ratings counts."""
    breakdown = {criterion: scores[criterion] for criterion in criteria if criterion in scores}
    if not breakdown:
        return _unscored(clip)
    return clip.model_copy(update={"score": _score(breakdown), "score_breakdown": breakdown})


def _score(breakdown: Dict[ScoreCriterionEnum, int]) -> float:
    """Weighted mean of the ratings mapped from RATING_MIN..RATING_MAX to 0..1, with the weights of the rated
    criteria renormalised to sum 1."""
    weights = sum(CLIP_SCORE_WEIGHTS[criterion] for criterion in breakdown)
    weighted = sum(
        CLIP_SCORE_WEIGHTS[criterion] * (rating - RATING_MIN) / (RATING_MAX - RATING_MIN)
        for criterion, rating in breakdown.items()
    )
    return round(weighted / weights, CLIP_SCORE_DECIMALS)


def _rank_key(clip: ClipProposal) -> Tuple[bool, float, float]:
    """Scored clips first, highest score first, then the earlier start in the video."""
    return clip.score is None, -(clip.score or 0.0), _start(clip)


def _unscored(clip: ClipProposal) -> ClipProposal:
    return clip.model_copy(update={"score": None, "score_breakdown": None})


def _start(clip: ClipProposal) -> float:
    """Where the clip starts in the original recording."""
    return clip.intervals[0].start


def _numbered(clips: Sequence[ClipProposal]) -> List[ClipProposal]:
    return [clip.model_copy(update={"position": position}) for position, clip in enumerate(clips, FIRST_POSITION)]
