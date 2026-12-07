import json
import uuid
from pathlib import Path

import pytest

from app.core.config import (
    PROMPT_CLIP_CANDIDATES,
    PROMPT_TOPIC_SEGMENTATION,
    JobStatusEnum,
    JobStepProcessingEnum,
)
from app.schemas.clips import ClipOptions, ClipProposalDocument
from app.schemas.job import ClipProposalParams, JobRequestMessage
from app.services.storage.local import LocalStorage
from app.services.workflow.clip_proposal_pipeline import run_clip_proposal
from fake_llm_provider import FakeLLMProvider
from in_memory_object_storage import InMemoryObjectStorage

TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
SNAPSHOT_KEY = "clips/job/transcript.json"
TRANSCRIPT_ID = uuid.uuid4()
OPTIONS = ClipOptions(min_duration_seconds=20, max_duration_seconds=45, topic="inflação")
STEPS = [
    JobStepProcessingEnum.INITIALIZING,
    JobStepProcessingEnum.SEGMENTING_TOPICS,
    JobStepProcessingEnum.PROPOSING_CLIPS,
    JobStepProcessingEnum.VALIDATING_CLIPS,
    JobStepProcessingEnum.PERSISTING_RESULTS,
    JobStepProcessingEnum.CLEANING_UP,
]


def topics_reply(*spans):
    return json.dumps({"topics": [
        {"first_sentence": first, "last_sentence": last, "title": f"Tema {number}", "summary": "Resumo do tema."}
        for number, (first, last) in enumerate(spans)
    ]})


def candidates_reply(*ranges):
    return json.dumps({"candidates": [
        {"ranges": [{"first": first, "last": last}], "title": "Excerto", "rationale": "Argumento completo."}
        for first, last in ranges
    ]})


TOPICS = topics_reply((0, 13), (14, 26), (27, 39))
# The last candidate points at sentences of the first topic, so validation discards it as unknown_sentence.
CANDIDATES = [candidates_reply((3, 7)), candidates_reply((15, 19)), candidates_reply((33, 37), (5, 8))]


def provider(candidates=CANDIDATES, topics=TOPICS):
    return FakeLLMProvider({PROMPT_TOPIC_SEGMENTATION: [topics], PROMPT_CLIP_CANDIDATES: list(candidates)})


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "media")


@pytest.fixture
def project_id():
    return str(uuid.uuid4())


@pytest.fixture
def object_storage(project_id):
    storage = InMemoryObjectStorage()
    storage.objects[(project_id, SNAPSHOT_KEY)] = TRANSCRIPT.read_bytes()
    return storage


def request(project_id, transcript_key=SNAPSHOT_KEY):
    return JobRequestMessage(
        job_id=uuid.uuid4(),
        project_id=project_id,
        parameters=ClipProposalParams(transcript_id=TRANSCRIPT_ID, options=OPTIONS),
        transcript_key=transcript_key,
    )


def run(storage, object_storage, llm_provider, job):
    events = []
    final = run_clip_proposal(storage, object_storage, llm_provider, job, events.append)
    return final, events


def stored_document(object_storage, project_id, final):
    return ClipProposalDocument.model_validate_json(object_storage.objects[(project_id, final.output["proposals_key"])])


def test_proposals_are_stored_and_reported(storage, object_storage, project_id):
    job, llm_provider = request(project_id), provider()

    final, events = run(storage, object_storage, llm_provider, job)

    assert final.status == JobStatusEnum.COMPLETED, final.error_message
    assert [event.step for event in events[:-1] if event.step_progress == 0] == STEPS
    output = final.output
    assert output["proposals_key"] == f"clips/{job.job_id}/proposals.json"
    assert (output["topic_count"], output["candidate_count"], output["clip_count"]) == (3, 4, 3)
    assert output["discarded_count"] == {
        "unknown_sentence": 1, "too_short": 0, "too_long": 0, "fabricated_quote": 0, "duplicate": 0, "below_rank": 0,
    }
    assert (output["llm"], output["llm_call_count"]) == ({"provider": "fake", "model": "fake-model"}, 4)
    sent_versions = {sent.prompt_name: sent.prompt_version for sent in llm_provider.requests}
    assert output["prompt_versions"] == sent_versions
    assert set(sent_versions) == {PROMPT_TOPIC_SEGMENTATION, PROMPT_CLIP_CANDIDATES}


def test_the_stored_document_holds_the_clips_with_exact_intervals(storage, object_storage, project_id):
    final, _ = run(storage, object_storage, provider(), request(project_id))

    document = stored_document(object_storage, project_id, final)
    assert (document.ai_generated, document.transcript_id, document.options) == (True, TRANSCRIPT_ID, OPTIONS)
    assert [topic.first_sentence for topic in document.topics] == [0, 14, 27]
    first, second, third = document.clips
    assert [(clip.position, clip.topic_position) for clip in document.clips] == [(0, 0), (1, 1), (2, 2)]
    assert (first.intervals[0].first_sentence, first.intervals[0].last_sentence) == (3, 7)
    assert (first.intervals[0].start, first.intervals[0].end) == (13.72, 36.32)
    assert [(clip.intervals[0].first_sentence, clip.intervals[0].last_sentence) for clip in (second, third)] == [
        (15, 19), (33, 37),
    ]
    assert all(clip.score is None for clip in document.clips)
    assert [(item.topic_position, item.reason.value) for item in document.discarded] == [(2, "unknown_sentence")]


def test_each_topic_reports_the_progress_of_the_candidates(storage, object_storage, project_id):
    _, events = run(storage, object_storage, provider(), request(project_id))

    def progress(step):
        return [event.step_progress for event in events if event.step == step]

    assert progress(JobStepProcessingEnum.SEGMENTING_TOPICS) == [0, 100]
    assert progress(JobStepProcessingEnum.PROPOSING_CLIPS) == pytest.approx([0, 100 / 3, 200 / 3, 100])


def test_no_valid_clip_still_completes_the_job(storage, object_storage, project_id):
    empty = [candidates_reply()] * 3

    final, _ = run(storage, object_storage, provider(candidates=empty), request(project_id))

    assert final.status == JobStatusEnum.COMPLETED
    assert (final.output["candidate_count"], final.output["clip_count"]) == (0, 0)
    assert stored_document(object_storage, project_id, final).clips == []


def test_scratch_files_are_removed_and_other_job_files_are_kept(storage, object_storage, project_id):
    other_job_file = storage.path(project_id, "clips", "other-job", "transcript.json")
    other_job_file.write_text("{}")
    job = request(project_id)

    run(storage, object_storage, provider(), job)

    assert not (storage.project_dir(project_id) / "clips" / str(job.job_id)).exists()
    assert other_job_file.read_text() == "{}"
