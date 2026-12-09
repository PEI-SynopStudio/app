import os
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.schemas.clips import ClipOptions
from app.schemas.transcript import TranscriptDocument
from app.services.clips.candidates import propose_candidates
from app.services.clips.sentences import build_sentences
from app.services.clips.subject import describe_subject, keep_on_subject
from app.services.clips.topics import segment_topics
from app.services.clips.validation import validate_candidates
from app.services.llm.client import LLMClient
from app.services.llm.factory import get_llm_provider, get_llm_settings

TEST_LLM_PROFILE = os.environ.get("TEST_LLM_PROFILE")
TEST_LLM_TRANSCRIPT = os.environ.get("TEST_LLM_TRANSCRIPT")
TEST_LLM_CLIP_TOPIC = os.environ.get("TEST_LLM_CLIP_TOPIC")
CLIPS_DATA = Path(__file__).parent / "data" / "clips"
TRANSCRIPTS = [CLIPS_DATA / "short_transcript.json"] + ([Path(TEST_LLM_TRANSCRIPT)] if TEST_LLM_TRANSCRIPT else [])

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not TEST_LLM_PROFILE, reason="set TEST_LLM_PROFILE to run against a real model"),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", TEST_LLM_PROFILE)
    get_settings.cache_clear()
    get_llm_settings.cache_clear()
    yield LLMClient(get_llm_provider())
    get_settings.cache_clear()
    get_llm_settings.cache_clear()


def timecode(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


@pytest.mark.parametrize("path", TRANSCRIPTS, ids=lambda path: path.name)
def test_real_model_proposes_clips_that_pass_validation(client, path):
    document = TranscriptDocument.model_validate_json(path.read_bytes())
    sentences = build_sentences(document)
    options = ClipOptions(topic=TEST_LLM_CLIP_TOPIC)
    topics = segment_topics(client, sentences, document.language, lambda percent: None)
    criterion = describe_subject(client, topics, options, document.language)

    proposed = [
        candidate
        for topic in topics
        for candidate in propose_candidates(client, topic, sentences, options, document.language, criterion)
    ]
    candidates, off_subject = keep_on_subject(proposed)
    result = validate_candidates(candidates, sentences, topics, options)
    result.discarded.extend(off_subject)

    print(
        f"\n{path.name}: {len(sentences)} sentences, {len(topics)} topics, "
        f"{len(candidates)} candidates, {len(result.clips)} clips"
    )
    if criterion:
        print(f"counts: {criterion.counts}\ndoes not count: {criterion.does_not_count}")
    for clip in result.clips:
        warnings = [warning.value for warning in clip.warnings]
        print(f"[{clip.position}] topic {clip.topic_position}, {clip.duration_seconds:.1f} s {warnings} {clip.title}")
        print(f"    {clip.rationale}")
        for interval in clip.intervals:
            text = " ".join(item.text for item in sentences[interval.first_sentence : interval.last_sentence + 1])
            print(
                f"    {timecode(interval.start)}-{timecode(interval.end)} "
                f"sentences {interval.first_sentence}-{interval.last_sentence}: {text}"
            )
    for item in result.discarded:
        ranges = [(found.first, found.last) for found in item.ranges]
        print(f"discarded: topic {item.topic_position}, sentences {ranges}, {item.reason.value}")
    print(f"{len(client.calls)} LLM call(s), {sum(call.duration_seconds for call in client.calls):.1f} s")
    assert all(call.succeeded for call in client.calls)
    assert all(clip.rationale.strip() for clip in result.clips)
