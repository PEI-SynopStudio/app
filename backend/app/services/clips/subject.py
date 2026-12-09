import logging
from typing import List, Optional, Sequence, Tuple

from app.core.config import (
    CLIP_MIN_SUBJECT_RELEVANCE,
    LOG_SUBJECT_CRITERION_FAILED,
    PROMPT_CHAPTER_LINE,
    PROMPT_CRITERION_EMPTY,
    PROMPT_CRITERION_ITEM,
    PROMPT_LIST_SEPARATOR,
    PROMPT_NOT_SET,
    PROMPT_SUBJECT_CRITERION,
    SUBJECT_CRITERION_MAX_ITEMS,
    DiscardReasonEnum,
)
from app.schemas.clips import ClipCandidate, ClipOptions, DiscardedCandidate, SubjectCriterion, Topic
from app.services.llm.client import LLMClient
from app.services.llm.errors import LLMInvalidResponseError
from app.services.llm.prompts import Prompt, clean_user_text, render_prompt

logger = logging.getLogger(__name__)


# Turns the requested subject into what counts as it and what does not, once per job, before any excerpt is chosen.
# Source: docs/llm-contract.md section 8.2 (FR09, FR10).
def describe_subject(
    llm: LLMClient, topics: Sequence[Topic], options: ClipOptions, language: str
) -> Optional[SubjectCriterion]:
    """None without a subject, and when the model gives no valid criterion after its retries: the later prompts then
    use the subject alone. LLMUnavailableError goes up, since no clip can be proposed without the model."""
    if not subject_requested(options):
        return None
    try:
        reply = llm.complete_json(_prompt(topics, options, language), SubjectCriterion)
    except LLMInvalidResponseError:
        logger.warning(LOG_SUBJECT_CRITERION_FAILED)
        return None
    return SubjectCriterion(
        counts=reply.counts[:SUBJECT_CRITERION_MAX_ITEMS],
        does_not_count=reply.does_not_count[:SUBJECT_CRITERION_MAX_ITEMS],
    )


# Drops the candidates the model itself rated as not about the requested subject, before validation.
# Source: docs/llm-contract.md section 8.2 (FR09, FR10).
def keep_on_subject(candidates: Sequence[ClipCandidate]) -> Tuple[List[ClipCandidate], List[DiscardedCandidate]]:
    """Candidates without a relevance (no subject requested) are all kept."""
    kept: List[ClipCandidate] = []
    discarded: List[DiscardedCandidate] = []
    for candidate in candidates:
        if candidate.subject_relevance is not None and candidate.subject_relevance < CLIP_MIN_SUBJECT_RELEVANCE:
            discarded.append(
                DiscardedCandidate(
                    topic_position=candidate.topic_position,
                    ranges=list(candidate.ranges),
                    reason=DiscardReasonEnum.OFF_SUBJECT,
                )
            )
        else:
            kept.append(candidate)
    return kept, discarded


def prompt_criterion(criterion: Optional[SubjectCriterion]) -> Tuple[str, str]:
    """What counts and what does not, as lines for the candidate and rating prompts."""
    if criterion is None:
        return PROMPT_NOT_SET, PROMPT_NOT_SET
    return _lines(criterion.counts), _lines(criterion.does_not_count)


def prompt_option(text: Optional[str]) -> str:
    cleaned = clean_user_text(text) if text else ""
    return cleaned or PROMPT_NOT_SET


def subject_requested(options: ClipOptions) -> bool:
    """A subject made only of spaces or control characters is no subject."""
    return bool(options.topic and clean_user_text(options.topic))


def _prompt(topics: Sequence[Topic], options: ClipOptions, language: str) -> Prompt:
    return render_prompt(
        PROMPT_SUBJECT_CRITERION,
        language=language,
        max_items=str(SUBJECT_CRITERION_MAX_ITEMS),
        topic=prompt_option(options.topic),
        audience=prompt_option(options.audience),
        chapters=PROMPT_LIST_SEPARATOR.join(
            PROMPT_CHAPTER_LINE.format(title=clean_user_text(topic.title), summary=clean_user_text(topic.summary))
            for topic in topics
        ),
    )


def _lines(items: Sequence[str]) -> str:
    if not items:
        return PROMPT_CRITERION_EMPTY
    return PROMPT_LIST_SEPARATOR.join(PROMPT_CRITERION_ITEM.format(item=clean_user_text(item)) for item in items)
