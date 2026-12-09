import json
from pathlib import Path

import pytest

from app.core.config import (
    LLM_MAX_ATTEMPTS,
    LLM_UNAVAILABLE_RETRIES,
    PROMPT_CRITERION_EMPTY,
    PROMPT_NOT_SET,
    PROMPT_SUBJECT_CRITERION,
    SUBJECT_CRITERION_MAX_ITEMS,
    DiscardReasonEnum,
)
from app.schemas.clips import ClipCandidate, ClipOptions, SentenceRange, SubjectCriterion, Topic
from app.schemas.transcript import TranscriptDocument
from app.services.clips.sentences import build_sentences
from app.services.clips.subject import describe_subject, keep_on_subject, prompt_criterion
from app.services.llm.client import LLMClient
from app.services.llm.errors import LLMUnavailableError
from fake_llm_provider import FakeLLMProvider

SHORT_TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
SENTENCES = build_sentences(TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes()))
STORAGE = SentenceRange(first=15, last=19)


def topic(position, first, last, title, summary):
    return Topic(
        position=position,
        first_sentence=first,
        last_sentence=last,
        first_word=SENTENCES[first].first_word,
        last_word=SENTENCES[last].last_word,
        start=SENTENCES[first].start,
        end=SENTENCES[last].end,
        title=title,
        summary=summary,
    )


TOPICS = [
    topic(0, 0, 13, "Inflation in 2024", "Why prices rose less than expected."),
    topic(1, 14, 26, "Energy and the move to renewables", "Renewables, storage and grid investment in Portugal."),
]


def criterion_reply(counts, does_not_count):
    return json.dumps({"counts": counts, "does_not_count": does_not_count})


def describe(replies, options=ClipOptions(topic="energy storage"), language="pt"):
    provider = FakeLLMProvider({PROMPT_SUBJECT_CRITERION: replies})
    return describe_subject(LLMClient(provider), TOPICS, options, language), provider


def candidate(relevance):
    return ClipCandidate(topic_position=1, ranges=[STORAGE], title="Storage", rationale="Why.", subject_relevance=relevance)


def test_without_a_subject_no_criterion_is_asked():
    criterion, provider = describe([], ClipOptions())

    assert criterion is None
    assert provider.requests == []


def test_a_subject_of_spaces_asks_for_no_criterion():
    criterion, provider = describe([], ClipOptions(topic="  \n "))

    assert criterion is None
    assert provider.requests == []


def test_the_criterion_keeps_what_counts_and_what_does_not():
    criterion, _ = describe([criterion_reply(["a speaker explains how energy is stored"], ["a passing mention"])])

    assert criterion == SubjectCriterion(
        counts=["a speaker explains how energy is stored"], does_not_count=["a passing mention"]
    )


def test_items_beyond_the_maximum_are_ignored():
    items = [f"item {number}" for number in range(SUBJECT_CRITERION_MAX_ITEMS + 2)]

    criterion, _ = describe([criterion_reply(items, items)])

    assert criterion.counts == items[:SUBJECT_CRITERION_MAX_ITEMS]
    assert criterion.does_not_count == items[:SUBJECT_CRITERION_MAX_ITEMS]


def test_the_prompt_holds_the_request_and_the_chapters_but_no_sentences():
    options = ClipOptions(topic="Energy storage", audience="Pupils")

    _, provider = describe([criterion_reply(["x"], [])], options, language="xx")

    system, user = (message.content for message in provider.requests[0].messages)
    assert all(text in user for text in ("Energy storage", "Pupils", TOPICS[0].title, TOPICS[1].summary))
    assert SENTENCES[15].text not in user
    assert "xx" in system


def test_an_invalid_criterion_leaves_the_subject_alone():
    criterion, provider = describe(["not json"] * LLM_MAX_ATTEMPTS)

    assert criterion is None
    assert len(provider.requests) == LLM_MAX_ATTEMPTS


def test_an_unavailable_model_stops_the_job():
    with pytest.raises(LLMUnavailableError):
        describe([LLMUnavailableError("down")] * (LLM_UNAVAILABLE_RETRIES + 1))


def test_candidates_rated_below_the_minimum_are_discarded_as_off_subject():
    kept, discarded = keep_on_subject([candidate(5), candidate(4), candidate(3), candidate(1)])

    assert [item.subject_relevance for item in kept] == [5, 4]
    assert [(item.topic_position, item.ranges, item.reason) for item in discarded] == [
        (1, [STORAGE], DiscardReasonEnum.OFF_SUBJECT)
    ] * 2


def test_candidates_without_a_relevance_are_all_kept():
    kept, discarded = keep_on_subject([candidate(None)])

    assert len(kept) == 1
    assert discarded == []


def test_the_criterion_is_written_as_one_line_per_item():
    counts, does_not_count = prompt_criterion(
        SubjectCriterion(counts=["a student\ndescribes the course"], does_not_count=[])
    )

    assert counts == "- a student describes the course"
    assert does_not_count == PROMPT_CRITERION_EMPTY


def test_without_a_criterion_the_prompts_say_it_is_not_specified():
    assert prompt_criterion(None) == (PROMPT_NOT_SET, PROMPT_NOT_SET)
