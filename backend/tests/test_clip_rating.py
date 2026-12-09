import json
from pathlib import Path

import pytest

from app.core.config import (
    CLIP_RATING_BATCH_SIZE,
    LLM_MAX_ATTEMPTS,
    PROMPT_CLIP_RATING,
    PROMPT_NOT_SET,
    ScoreCriterionEnum,
)
from app.schemas.clips import ClipOptions, ClipProposal, ClipRating, SentenceRange, SubjectCriterion
from app.schemas.transcript import TranscriptDocument
from app.services.clips.ranking import rank_clips
from app.services.clips.rating import rate_clips
from app.services.clips.sentences import build_sentences, format_sentences
from app.services.clips.validation import build_intervals
from app.services.llm.client import LLMClient
from app.services.llm.errors import LLMInvalidResponseError
from fake_llm_provider import FakeLLMProvider

SHORT_TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
SENTENCES = build_sentences(TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes()))
GOOD = {"completeness": 5, "rigour": 5, "standalone": 4}
WEAK = {"completeness": 2, "rigour": 3, "standalone": 2}


def clip(position, *ranges):
    intervals = build_intervals([SentenceRange(first=first, last=last) for first, last in ranges], SENTENCES)
    return ClipProposal(
        position=position, topic_position=0, title=f"Clip {position}", rationale="Why.", intervals=intervals,
        duration_seconds=sum(interval.end - interval.start for interval in intervals),
    )


def reply(*ratings):
    return json.dumps(
        {"ratings": [{"clip": number, "reason": "Because.", "scores": scores} for number, scores in ratings]}
    )


def rate(clips, replies, options=ClipOptions()):
    provider = FakeLLMProvider({PROMPT_CLIP_RATING: replies})
    return rate_clips(LLMClient(provider), clips, SENTENCES, options, "pt"), provider


def user_message(provider, request=0):
    return provider.requests[request].messages[1].content


def test_batch_numbers_are_mapped_back_to_clip_positions():
    ratings, _ = rate([clip(5, (3, 5)), clip(9, (15, 18))], [reply((1, WEAK), (0, GOOD))])

    assert ratings == [ClipRating(clip_position=9, scores=WEAK), ClipRating(clip_position=5, scores=GOOD)]


def test_clips_are_rated_in_batches_numbered_from_zero():
    clips = [clip(position, (position, position)) for position in range(CLIP_RATING_BATCH_SIZE + 1)]
    first = reply(*[(number, GOOD) for number in range(CLIP_RATING_BATCH_SIZE)])

    ratings, provider = rate(clips, [first, reply((0, WEAK))])

    assert len(provider.requests) == 2
    assert "Clip 0 (" in user_message(provider, 1) and "Clip 1 (" not in user_message(provider, 1)
    assert ratings[-1] == ClipRating(clip_position=CLIP_RATING_BATCH_SIZE, scores=WEAK)


def test_the_prompt_shows_the_sentences_of_each_clip_and_marks_its_cuts():
    _, provider = rate([clip(0, (15, 16), (19, 19))], [reply((0, GOOD))])

    user = user_message(provider)
    assert format_sentences(SENTENCES[15:17]) in user and format_sentences(SENTENCES[19:20]) in user
    assert SENTENCES[17].text not in user
    assert "(the clip skips part of the talk here)" in user
    assert "Clip 0 (" in user


def test_topic_match_is_asked_and_kept_only_when_a_subject_is_requested():
    rated = {**GOOD, "topic_match": 4}

    without, provider = rate([clip(0, (3, 5))], [reply((0, rated))])
    assert "topic_match" not in user_message(provider)
    assert user_message(provider).count(PROMPT_NOT_SET) == 4
    assert ScoreCriterionEnum.TOPIC_MATCH not in without[0].scores

    with_topic, provider = rate([clip(0, (3, 5))], [reply((0, rated))], ClipOptions(topic="inflação"))
    assert "Rate each clip on these criteria: completeness, rigour, standalone, topic_match." in user_message(provider)
    assert "Subject: inflação" in user_message(provider)
    assert with_topic[0].scores[ScoreCriterionEnum.TOPIC_MATCH] == 4


def test_ratings_for_unknown_or_repeated_clips_are_ignored():
    ratings, _ = rate([clip(4, (3, 5))], [reply((0, GOOD), (0, WEAK), (3, WEAK))])

    assert ratings == [ClipRating(clip_position=4, scores=GOOD)]


def test_no_clips_need_no_call():
    ratings, provider = rate([], [])

    assert (ratings, provider.requests) == ([], [])


def test_the_ratings_order_the_clips_in_the_ranking():
    clips = [clip(0, (3, 5)), clip(1, (15, 18)), clip(2, (21, 23))]
    ratings, _ = rate(clips, [reply((0, WEAK), (1, GOOD))])

    ranked = rank_clips(clips, ratings, ClipOptions())

    assert [item.title for item in ranked.clips] == ["Clip 1", "Clip 0", "Clip 2"]
    assert ranked.clips[2].score is None


def test_a_rating_without_a_reason_is_an_invalid_reply():
    no_reason = json.dumps({"ratings": [{"clip": 0, "scores": GOOD}]})

    with pytest.raises(LLMInvalidResponseError):
        rate([clip(0, (3, 5))], [no_reason] * LLM_MAX_ATTEMPTS)


def test_the_criterion_goes_into_the_request_block():
    criterion = SubjectCriterion(counts=["a speaker explains inflation"], does_not_count=["a passing mention"])
    provider = FakeLLMProvider({PROMPT_CLIP_RATING: [reply((0, GOOD))]})

    rate_clips(LLMClient(provider), [clip(0, (3, 5))], SENTENCES, ClipOptions(topic="inflação"), "pt", criterion)

    user = user_message(provider)
    request = user[user.index("<request>") : user.index("</request>")]
    assert "- a speaker explains inflation" in request and "- a passing mention" in request


def test_a_subject_of_spaces_asks_for_no_topic_match():
    _, provider = rate([clip(0, (3, 5))], [reply((0, GOOD))], ClipOptions(topic="   "))

    assert "topic_match" not in user_message(provider)
