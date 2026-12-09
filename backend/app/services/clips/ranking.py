from typing import Dict, List, Optional, Sequence, Tuple

from app.core.config import (
    CLIP_MAX_PROPOSALS,
    CLIP_MIN_SUBJECT_RATING,
    CLIP_SCORE_DECIMALS,
    CLIP_SCORE_WEIGHTS,
    ERROR_CLIP_RATING_DUPLICATE,
    ERROR_CLIP_RATING_UNKNOWN,
    FIRST_POSITION,
    RATING_MAX,
    RATING_MIN,
    DiscardReasonEnum,
    ScoreCriterionEnum,
)
from app.schemas.clips import (
    ClipOptions,
    ClipProposal,
    ClipRating,
    DiscardedCandidate,
    SentenceRange,
    ValidationResult,
)
from app.services.clips.subject import subject_requested


# Orders validated clips by their LLM ratings and keeps the best CLIP_MAX_PROPOSALS.
# Source: docs/llm-contract.md section 10 (T4.15; FR10: relevance before engagement).
def rank_clips(
    clips: Sequence[ClipProposal], ratings: Optional[Sequence[ClipRating]], options: ClipOptions
) -> ValidationResult:
    """Deterministic, no LLM; the rules are in docs/llm-contract.md section 10. Without ratings (ranking off)
    every clip is kept in video order, with no score. With a subject, a clip rated below CLIP_MIN_SUBJECT_RATING on
    topic_match is discarded as off_subject before the ranking.

    Raises ValueError when a rating refers to a clip that is not in clips, or when a clip has more than one rating.
    """
    in_video_order = sorted(clips, key=_start)
    if ratings is None:
        return ValidationResult(clips=_numbered([_unscored(clip) for clip in in_video_order]), discarded=[])
    scores = _scores_by_clip(ratings, clips)
    criteria = _criteria(options)
    scored = [_scored(clip, scores.get(clip.position, {}), criteria) for clip in in_video_order]
    ranked = _numbered(sorted([clip for clip in scored if not _off_subject(clip)], key=_rank_key))
    return ValidationResult(
        clips=ranked[:CLIP_MAX_PROPOSALS],
        discarded=[_discarded(clip, DiscardReasonEnum.OFF_SUBJECT) for clip in scored if _off_subject(clip)]
        + [_discarded(clip, DiscardReasonEnum.BELOW_RANK) for clip in ranked[CLIP_MAX_PROPOSALS:]],
    )


def _criteria(options: ClipOptions) -> Tuple[ScoreCriterionEnum, ...]:
    """topic_match counts only when the user asked for a topic."""
    return tuple(
        criterion
        for criterion in CLIP_SCORE_WEIGHTS
        if criterion is not ScoreCriterionEnum.TOPIC_MATCH or subject_requested(options)
    )


def _scores_by_clip(
    ratings: Sequence[ClipRating], clips: Sequence[ClipProposal]
) -> Dict[int, Dict[ScoreCriterionEnum, int]]:
    """Ratings by clip position."""
    positions = {clip.position for clip in clips}
    scores: Dict[int, Dict[ScoreCriterionEnum, int]] = {}
    for rating in ratings:
        if rating.clip_position not in positions:
            raise ValueError(ERROR_CLIP_RATING_UNKNOWN.format(position=rating.clip_position))
        if rating.clip_position in scores:
            raise ValueError(ERROR_CLIP_RATING_DUPLICATE.format(position=rating.clip_position))
        scores[rating.clip_position] = rating.scores
    return scores


def _scored(
    clip: ClipProposal, scores: Dict[ScoreCriterionEnum, int], criteria: Sequence[ScoreCriterionEnum]
) -> ClipProposal:
    """No score when none of the clip's ratings counts."""
    breakdown = {criterion: scores[criterion] for criterion in criteria if criterion in scores}
    if not breakdown:
        return _unscored(clip)
    return clip.model_copy(update={"score": _score(breakdown), "score_breakdown": breakdown})


def _score(breakdown: Dict[ScoreCriterionEnum, int]) -> float:
    weights = sum(CLIP_SCORE_WEIGHTS[criterion] for criterion in breakdown)
    weighted = sum(
        CLIP_SCORE_WEIGHTS[criterion] * (rating - RATING_MIN) / (RATING_MAX - RATING_MIN)
        for criterion, rating in breakdown.items()
    )
    return round(weighted / weights, CLIP_SCORE_DECIMALS)


def _rank_key(clip: ClipProposal) -> Tuple[bool, float, float]:
    """Scored clips first, highest score first, then the earlier start."""
    return clip.score is None, -(clip.score or 0.0), _start(clip)


def _off_subject(clip: ClipProposal) -> bool:
    """topic_match is asked only with a subject; a clip the model did not rate on it is kept."""
    rating = (clip.score_breakdown or {}).get(ScoreCriterionEnum.TOPIC_MATCH)
    return rating is not None and rating < CLIP_MIN_SUBJECT_RATING


def _discarded(clip: ClipProposal, reason: DiscardReasonEnum) -> DiscardedCandidate:
    return DiscardedCandidate(
        topic_position=clip.topic_position,
        ranges=[SentenceRange(first=item.first_sentence, last=item.last_sentence) for item in clip.intervals],
        reason=reason,
    )


def _unscored(clip: ClipProposal) -> ClipProposal:
    return clip.model_copy(update={"score": None, "score_breakdown": None})


def _start(clip: ClipProposal) -> float:
    return clip.intervals[0].start


def _numbered(clips: Sequence[ClipProposal]) -> List[ClipProposal]:
    return [clip.model_copy(update={"position": position}) for position, clip in enumerate(clips, FIRST_POSITION)]
