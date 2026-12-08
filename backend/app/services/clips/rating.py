import logging
from typing import Dict, List, Sequence

from app.core.config import (
    CLIP_RATING_BATCH_SIZE,
    FIRST_POSITION,
    LOG_CLIP_RATING_IGNORED,
    PROMPT_CLIP_CUT,
    PROMPT_CLIP_HEADER,
    PROMPT_CLIP_RATING,
    PROMPT_CLIP_SEPARATOR,
    PROMPT_CRITERIA_SEPARATOR,
    PROMPT_SENTENCE_SEPARATOR,
    ScoreCriterionEnum,
)
from app.schemas.clips import ClipOptions, ClipProposal, ClipRating, RatingReply, Sentence
from app.services.clips.candidates import prompt_option
from app.services.clips.sentences import format_sentences
from app.services.llm.client import LLMClient
from app.services.llm.prompts import Prompt, render_prompt

logger = logging.getLogger(__name__)


def rate_clips(
    llm: LLMClient, clips: Sequence[ClipProposal], sentences: Sequence[Sentence], options: ClipOptions, language: str
) -> List[ClipRating]:
    criteria = [
        criterion
        for criterion in ScoreCriterionEnum
        if criterion is not ScoreCriterionEnum.TOPIC_MATCH or options.topic
    ]
    ratings: List[ClipRating] = []
    for start in range(FIRST_POSITION, len(clips), CLIP_RATING_BATCH_SIZE):
        batch = clips[start : start + CLIP_RATING_BATCH_SIZE]
        ratings += _rate_batch(llm, batch, sentences, options, language, criteria)
    return ratings


def _rate_batch(
    llm: LLMClient,
    batch: Sequence[ClipProposal],
    sentences: Sequence[Sentence],
    options: ClipOptions,
    language: str,
    criteria: Sequence[ScoreCriterionEnum],
) -> List[ClipRating]:
    reply = llm.complete_json(_prompt(batch, sentences, options, language, criteria), RatingReply)
    ratings: Dict[int, ClipRating] = {}
    for draft in reply.ratings:
        if draft.clip >= len(batch) or draft.clip in ratings:
            logger.warning(LOG_CLIP_RATING_IGNORED, draft.clip, len(batch))
            continue
        scores = {criterion: rating for criterion, rating in draft.scores.items() if criterion in criteria}
        ratings[draft.clip] = ClipRating(clip_position=batch[draft.clip].position, scores=scores)
    return list(ratings.values())


def _prompt(
    batch: Sequence[ClipProposal],
    sentences: Sequence[Sentence],
    options: ClipOptions,
    language: str,
    criteria: Sequence[ScoreCriterionEnum],
) -> Prompt:
    return render_prompt(
        PROMPT_CLIP_RATING,
        language=language,
        clips=PROMPT_CLIP_SEPARATOR.join(
            _clip(number, clip, sentences) for number, clip in enumerate(batch, FIRST_POSITION)
        ),
        topic=prompt_option(options.topic),
        audience=prompt_option(options.audience),
        criteria=PROMPT_CRITERIA_SEPARATOR.join(criterion.value for criterion in criteria),
    )


def _clip(number: int, clip: ClipProposal, sentences: Sequence[Sentence]) -> str:
    header = PROMPT_CLIP_HEADER.format(number=number, duration=round(clip.duration_seconds))
    parts = [
        format_sentences(sentences[interval.first_sentence : interval.last_sentence + 1])
        for interval in clip.intervals
    ]
    return PROMPT_SENTENCE_SEPARATOR.join([header, PROMPT_CLIP_CUT.join(parts)])
