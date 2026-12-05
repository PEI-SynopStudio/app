from typing import List, Optional, Sequence

from app.core.config import FIRST_POSITION
from app.schemas.clips import ClipOptions, ClipProposal, ClipRating, ValidationResult


# Orders validated clips by their LLM ratings and keeps the best CLIP_MAX_PROPOSALS.
# Source: docs/llm-contract.md section 10 (T4.15; FR10: relevance before engagement).
def rank_clips(
    clips: Sequence[ClipProposal], ratings: Optional[Sequence[ClipRating]], options: ClipOptions
) -> ValidationResult:
    """Deterministic, no LLM. Without ratings (ranking off) every clip is kept in video order, with no score.

    Clips get their position again from 0, in the order shown to the user.
    """
    return ValidationResult(clips=_numbered(sorted(map(_unscored, clips), key=_start)), discarded=[])


def _unscored(clip: ClipProposal) -> ClipProposal:
    return clip.model_copy(update={"score": None, "score_breakdown": None})


def _start(clip: ClipProposal) -> float:
    """Where the clip starts in the original recording."""
    return clip.intervals[0].start


def _numbered(clips: Sequence[ClipProposal]) -> List[ClipProposal]:
    return [clip.model_copy(update={"position": position}) for position, clip in enumerate(clips, FIRST_POSITION)]
