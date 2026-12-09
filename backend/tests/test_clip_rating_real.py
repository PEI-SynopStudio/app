import pytest

from app.schemas.clips import ClipOptions
from app.schemas.transcript import TranscriptDocument
from app.services.clips.candidates import propose_candidates
from app.services.clips.ranking import rank_clips
from app.services.clips.rating import rate_clips
from app.services.clips.sentences import build_sentences
from app.services.clips.subject import describe_subject, keep_on_subject
from app.services.clips.topics import segment_topics
from app.services.clips.validation import validate_candidates
from test_clip_candidates_real import TEST_LLM_CLIP_TOPIC, TEST_LLM_PROFILE, TRANSCRIPTS, client, timecode  # noqa: F401

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not TEST_LLM_PROFILE, reason="set TEST_LLM_PROFILE to run against a real model"),
]


@pytest.mark.parametrize("path", TRANSCRIPTS, ids=lambda path: path.name)
def test_real_model_rates_every_validated_clip(client, path):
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
    candidates, _ = keep_on_subject(proposed)
    clips = validate_candidates(candidates, sentences, topics, options).clips

    ratings = rate_clips(client, clips, sentences, options, document.language, criterion)
    ranked = rank_clips(clips, ratings, options)

    print(f"\n{path.name}: {len(clips)} clips, {len(ratings)} rated, subject {options.topic!r}")
    for clip in ranked.clips:
        breakdown = {criterion.value: rating for criterion, rating in (clip.score_breakdown or {}).items()}
        print(f"[{clip.position}] score {clip.score} {breakdown} at {timecode(clip.intervals[0].start)}: {clip.title}")
    for item in ranked.discarded:
        ranges = [(found.first, found.last) for found in item.ranges]
        print(f"{item.reason.value}: topic {item.topic_position}, sentences {ranges}")
    print(f"{len(client.calls)} LLM call(s), {sum(call.duration_seconds for call in client.calls):.1f} s")
    assert all(call.succeeded for call in client.calls)
    assert sorted(rating.clip_position for rating in ratings) == sorted(clip.position for clip in clips)
