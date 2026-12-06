import os
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.schemas.transcript import TranscriptDocument
from app.services.clips.sentences import build_sentences
from app.services.clips.topics import segment_topics
from app.services.llm.client import LLMClient
from app.services.llm.factory import get_llm_provider, get_llm_settings

TEST_LLM_PROFILE = os.environ.get("TEST_LLM_PROFILE")
TEST_LLM_TRANSCRIPT = os.environ.get("TEST_LLM_TRANSCRIPT")
CLIPS_DATA = Path(__file__).parent / "data" / "clips"
TRANSCRIPTS = [CLIPS_DATA / "short_transcript.json", CLIPS_DATA / "lecture_transcript.json"] + (
    [Path(TEST_LLM_TRANSCRIPT)] if TEST_LLM_TRANSCRIPT else []
)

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
def test_real_model_splits_the_transcript_into_topics_that_cover_it(client, path):
    if not path.is_file():
        pytest.skip(f"{path} does not exist")
    document = TranscriptDocument.model_validate_json(path.read_bytes())
    sentences = build_sentences(document)

    topics = segment_topics(client, sentences, document.language, lambda percent: None)

    print(f"\n{path.name}: {len(sentences)} sentences, {len(topics)} topics")
    for topic in topics:
        print(
            f"[{topic.position}] sentences {topic.first_sentence}-{topic.last_sentence} "
            f"({timecode(topic.start)}-{timecode(topic.end)}) {topic.title}\n    {topic.summary}"
        )
    print(f"{len(client.calls)} LLM call(s), {sum(call.duration_seconds for call in client.calls):.1f} s")
    assert topics[0].first_sentence == 0
    assert topics[-1].last_sentence == len(sentences) - 1
    assert all(following.first_sentence == previous.last_sentence + 1 for previous, following in zip(topics, topics[1:]))
    assert all(call.succeeded for call in client.calls)
