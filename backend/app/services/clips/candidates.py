from typing import List, Optional, Sequence

from app.core.config import CLIP_MAX_CANDIDATES_PER_TOPIC, PROMPT_CLIP_CANDIDATES, PROMPT_NOT_SET
from app.schemas.clips import CandidateReply, ClipCandidate, ClipOptions, Sentence, Topic
from app.services.clips.sentences import format_sentences
from app.services.llm.client import LLMClient
from app.services.llm.prompts import Prompt, clean_user_text, render_prompt


def propose_candidates(
    llm: LLMClient, topic: Topic, sentences: Sequence[Sentence], options: ClipOptions, language: str
) -> List[ClipCandidate]:
    reply = llm.complete_json(_prompt(topic, sentences, options, language), CandidateReply)
    return [
        ClipCandidate(topic_position=topic.position, ranges=draft.ranges, title=draft.title, rationale=draft.rationale)
        for draft in reply.candidates[:CLIP_MAX_CANDIDATES_PER_TOPIC]
    ]


def _prompt(topic: Topic, sentences: Sequence[Sentence], options: ClipOptions, language: str) -> Prompt:
    return render_prompt(
        PROMPT_CLIP_CANDIDATES,
        language=language,
        topic_title=topic.title,
        topic_summary=topic.summary,
        sentences=format_sentences(sentences[topic.first_sentence : topic.last_sentence + 1]),
        min_duration_seconds=str(options.min_duration_seconds),
        max_duration_seconds=str(options.max_duration_seconds),
        topic=prompt_option(options.topic),
        audience=prompt_option(options.audience),
        max_candidates=str(CLIP_MAX_CANDIDATES_PER_TOPIC),
    )


def prompt_option(text: Optional[str]) -> str:
    cleaned = clean_user_text(text) if text else ""
    return cleaned or PROMPT_NOT_SET
