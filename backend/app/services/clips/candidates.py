from typing import List, Optional, Sequence

from app.core.config import CLIP_MAX_CANDIDATES_PER_TOPIC, PROMPT_CLIP_CANDIDATES
from app.schemas.clips import (
    CandidateReply,
    ClipCandidate,
    ClipOptions,
    Sentence,
    SubjectCandidateDraft,
    SubjectCandidateReply,
    SubjectCriterion,
    Topic,
)
from app.services.clips.sentences import format_sentences
from app.services.clips.subject import prompt_criterion, prompt_option, subject_requested
from app.services.llm.client import LLMClient
from app.services.llm.prompts import Prompt, render_prompt


def propose_candidates(
    llm: LLMClient,
    topic: Topic,
    sentences: Sequence[Sentence],
    options: ClipOptions,
    language: str,
    criterion: Optional[SubjectCriterion] = None,
) -> List[ClipCandidate]:
    """With a subject, the model also rates each candidate against the criterion: the best rated are kept, and
    keep_on_subject drops those below the minimum."""
    prompt = _prompt(topic, sentences, options, language, criterion)
    if not subject_requested(options):
        reply = llm.complete_json(prompt, CandidateReply)
        return [
            ClipCandidate(topic_position=topic.position, ranges=draft.ranges, title=draft.title, rationale=draft.rationale)
            for draft in reply.candidates[:CLIP_MAX_CANDIDATES_PER_TOPIC]
        ]
    subject_reply = llm.complete_json(prompt, SubjectCandidateReply)
    best = sorted(subject_reply.candidates, key=_relevance, reverse=True)[:CLIP_MAX_CANDIDATES_PER_TOPIC]
    return [
        ClipCandidate(
            topic_position=topic.position,
            ranges=draft.ranges,
            title=draft.title,
            rationale=draft.rationale,
            subject_relevance=draft.subject_relevance,
        )
        for draft in best
    ]


def _prompt(
    topic: Topic,
    sentences: Sequence[Sentence],
    options: ClipOptions,
    language: str,
    criterion: Optional[SubjectCriterion],
) -> Prompt:
    counts, does_not_count = prompt_criterion(criterion)
    return render_prompt(
        PROMPT_CLIP_CANDIDATES,
        language=language,
        topic_title=topic.title,
        topic_summary=topic.summary,
        sentences=format_sentences(sentences[topic.first_sentence : topic.last_sentence + 1]),
        min_duration_seconds=str(options.min_duration_seconds),
        max_duration_seconds=str(options.max_duration_seconds),
        topic=prompt_option(options.topic),
        counts=counts,
        does_not_count=does_not_count,
        audience=prompt_option(options.audience),
        max_candidates=str(CLIP_MAX_CANDIDATES_PER_TOPIC),
    )


def _relevance(draft: SubjectCandidateDraft) -> int:
    """sorted is stable: candidates with the same relevance keep the model's order, best first."""
    return draft.subject_relevance
