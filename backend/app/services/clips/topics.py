from dataclasses import dataclass
from typing import Dict, List, Sequence

from app.core.config import (
    ERROR_TOPICS_NO_SENTENCES,
    FIRST_POSITION,
    PROGRESS_MAX,
    PROMPT_TOPIC_SEGMENTATION,
    TOPIC_MIN_SECONDS,
    TOPIC_WINDOW_OVERLAP_SENTENCES,
    TOPIC_WINDOW_SENTENCES,
    TRANSCRIPT_TIME_DECIMALS,
)
from app.schemas.clips import Sentence, Topic, TopicDraft, TopicReply
from app.services.clips.sentences import format_sentences
from app.services.llm.client import LLMClient
from app.services.llm.prompts import Prompt, render_prompt
from app.services.video.ingestion import ProgressCallback


@dataclass(frozen=True)
class _Window:
    first: int
    last: int
    owned_first: int
    owned_last: int


def segment_topics(
    llm: LLMClient, sentences: Sequence[Sentence], language: str, report: ProgressCallback
) -> List[Topic]:
    if not sentences:
        raise ValueError(ERROR_TOPICS_NO_SENTENCES)
    windows = _windows(len(sentences))
    starts: Dict[int, TopicDraft] = {}
    for done, window in enumerate(windows, start=1):
        reply = llm.complete_json(_prompt(sentences, window, language), TopicReply)
        for draft in _clamped(reply.topics, window):
            if window.owned_first <= draft.first_sentence <= window.owned_last:
                starts.setdefault(draft.first_sentence, draft)
        report(PROGRESS_MAX * done / len(windows))
    spans = _join_short(_spans([starts[first] for first in sorted(starts)], len(sentences)), sentences)
    return [_topic(position, span, sentences) for position, span in enumerate(spans)]


def _windows(count: int) -> List[_Window]:
    firsts = [FIRST_POSITION]
    while count - firsts[-1] - TOPIC_WINDOW_SENTENCES >= TOPIC_WINDOW_OVERLAP_SENTENCES:
        firsts.append(firsts[-1] + TOPIC_WINDOW_SENTENCES - TOPIC_WINDOW_OVERLAP_SENTENCES)
    lasts = [first + TOPIC_WINDOW_SENTENCES - 1 for first in firsts[:-1]] + [count - 1]
    cuts = [(following + last + 1) // 2 for following, last in zip(firsts[1:], lasts)]
    owned_firsts = [FIRST_POSITION] + cuts
    owned_lasts = [cut - 1 for cut in cuts] + [count - 1]
    return [_Window(*bounds) for bounds in zip(firsts, lasts, owned_firsts, owned_lasts)]


def _prompt(sentences: Sequence[Sentence], window: _Window, language: str) -> Prompt:
    return render_prompt(
        PROMPT_TOPIC_SEGMENTATION,
        language=language,
        first_sentence=str(window.first),
        last_sentence=str(window.last),
        sentences=format_sentences(sentences[window.first : window.last + 1]),
    )


def _clamped(drafts: Sequence[TopicDraft], window: _Window) -> List[TopicDraft]:
    clamped = sorted(
        (
            draft.model_copy(update={"first_sentence": min(max(draft.first_sentence, window.first), window.last)})
            for draft in drafts
        ),
        key=lambda draft: draft.first_sentence,
    )
    if window.first == FIRST_POSITION:
        clamped[0] = clamped[0].model_copy(update={"first_sentence": FIRST_POSITION})
    return clamped


def _spans(starts: Sequence[TopicDraft], count: int) -> List[TopicDraft]:
    lasts = [draft.first_sentence - 1 for draft in starts[1:]] + [count - 1]
    return [draft.model_copy(update={"last_sentence": last}) for draft, last in zip(starts, lasts)]


def _join_short(spans: List[TopicDraft], sentences: Sequence[Sentence]) -> List[TopicDraft]:
    joined = [(span, _seconds(span, sentences)) for span in spans]
    while len(joined) > 1:
        lengths = [_seconds(span, sentences) for span, _ in joined]
        short = min(range(len(joined)), key=lambda i: lengths[i])
        if lengths[short] >= TOPIC_MIN_SECONDS:
            break
        neighbours = [i for i in (short - 1, short + 1) if FIRST_POSITION <= i < len(joined)]
        first, last = sorted((short, min(neighbours, key=lambda i: lengths[i])))
        kept, seconds = max(joined[first], joined[last], key=lambda item: item[1])
        joined[first] = (
            kept.model_copy(
                update={"first_sentence": joined[first][0].first_sentence, "last_sentence": joined[last][0].last_sentence}
            ),
            seconds,
        )
        del joined[last]
    return [span for span, _ in joined]


def _seconds(span: TopicDraft, sentences: Sequence[Sentence]) -> float:
    return round(sentences[span.last_sentence].end - sentences[span.first_sentence].start, TRANSCRIPT_TIME_DECIMALS)


def _topic(position: int, span: TopicDraft, sentences: Sequence[Sentence]) -> Topic:
    first, last = sentences[span.first_sentence], sentences[span.last_sentence]
    return Topic(
        position=position,
        first_sentence=first.index,
        last_sentence=last.index,
        first_word=first.first_word,
        last_word=last.last_word,
        start=first.start,
        end=last.end,
        title=span.title,
        summary=span.summary,
    )
