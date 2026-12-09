import json
import uuid
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import (
    ERROR_CLIP_PROPOSAL_INTERNAL,
    ERROR_LLM_UNAVAILABLE,
    ERROR_STORAGE_UNAVAILABLE,
    LLM_MAX_ATTEMPTS,
    LLM_UNAVAILABLE_RETRIES,
    PROMPT_CLIP_CANDIDATES,
    PROMPT_CLIP_RATING,
    PROMPT_SUBJECT_CRITERION,
    PROMPT_TOPIC_SEGMENTATION,
    AuditAction,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    get_settings,
)
from app.database.models import AuditLog
from app.schemas.clips import ClipOptions, ClipProposalDocument, SubjectCriterion
from app.schemas.job import ClipProposalParams, JobRequestMessage
from app.schemas.transcript import TranscriptDocument
from app.services.llm import client as llm_client
from app.services.llm.errors import LLMUnavailableError
from app.services.storage.local import LocalStorage
from app.services.workflow import clip_proposal_pipeline
from app.services.workflow.clip_proposal_pipeline import run_clip_proposal
from app.services.workflow.jobs import apply_job_event
from fake_llm_provider import FakeLLMProvider
from in_memory_object_storage import InMemoryObjectStorage, UnavailableObjectStorage
from test_api_clips import client  # noqa: F401
from test_api_transcripts import own
from test_submission import dispatcher  # noqa: F401
from test_transcription_results import TRANSCRIPT_KEY, completed, transcription  # noqa: F401

TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
SNAPSHOT_KEY = "clips/job/transcript.json"
TRANSCRIPT_ID = uuid.uuid4()
OPTIONS = ClipOptions(min_duration_seconds=20, max_duration_seconds=45)
SUBJECT_OPTIONS = OPTIONS.model_copy(update={"topic": "inflação"})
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


def request(project_id, transcript_key=SNAPSHOT_KEY, options=OPTIONS):
    return JobRequestMessage(
        job_id=uuid.uuid4(),
        project_id=project_id,
        parameters=ClipProposalParams(transcript_id=TRANSCRIPT_ID, options=options),
        transcript_key=transcript_key,
    )


def run(storage, object_storage, llm_provider, job):
    events = []
    final = run_clip_proposal(storage, object_storage, llm_provider, job, events.append)
    return final, events


def stored_document(object_storage, project_id, final):
    return ClipProposalDocument.model_validate_json(object_storage.objects[(project_id, final.output["proposals_key"])])


def scratch_dir(storage, project_id, job):
    return storage.project_dir(project_id) / "clips" / str(job.job_id)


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
        "off_subject": 0,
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


def test_an_unreachable_model_fails_as_unavailable(storage, object_storage, project_id, monkeypatch):
    monkeypatch.setattr(llm_client, "sleep", lambda seconds: None)
    down = [LLMUnavailableError("http://ollama:11434 refused the connection")] * (LLM_UNAVAILABLE_RETRIES + 1)
    job = request(project_id)

    final, _ = run(storage, object_storage, FakeLLMProvider({PROMPT_TOPIC_SEGMENTATION: down}), job)

    assert (final.status, final.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.MODEL_UNAVAILABLE)
    assert final.error_message == ERROR_LLM_UNAVAILABLE
    assert not scratch_dir(storage, project_id, job).exists()


def test_replies_that_never_fit_the_schema_fail_as_invalid(storage, object_storage, project_id):
    job = request(project_id)

    final, _ = run(storage, object_storage, provider(candidates=["not json"] * LLM_MAX_ATTEMPTS), job)

    assert final.error_code == JobErrorCodeEnum.LLM_INVALID_RESPONSE
    assert PROMPT_CLIP_CANDIDATES in final.error_message
    assert not scratch_dir(storage, project_id, job).exists()


@pytest.mark.parametrize("snapshot", [
    None,
    b'{"language": "pt", "segments": "not a list"}',
    TranscriptDocument(language="pt", segments=[]).model_dump_json().encode(),
], ids=["missing key", "invalid snapshot", "no words"])
def test_a_snapshot_that_cannot_be_used_is_an_invalid_source(storage, project_id, snapshot):
    object_storage = InMemoryObjectStorage()
    if snapshot is not None:
        object_storage.objects[(project_id, SNAPSHOT_KEY)] = snapshot
    job = request(project_id, transcript_key=SNAPSHOT_KEY if snapshot is not None else None)

    final, _ = run(storage, object_storage, provider(), job)

    assert (final.status, final.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.INVALID_SOURCE)
    assert not scratch_dir(storage, project_id, job).exists()


def test_storage_outage_fails_as_internal_error(storage, project_id):
    final, _ = run(storage, UnavailableObjectStorage(), provider(), request(project_id))

    assert (final.error_code, final.error_message) == (JobErrorCodeEnum.INTERNAL_ERROR, ERROR_STORAGE_UNAVAILABLE)


def test_unexpected_error_is_reported_and_raised(storage, object_storage, project_id, monkeypatch):
    def broken(*args):
        raise KeyError("bug")

    monkeypatch.setattr(clip_proposal_pipeline, "validate_candidates", broken)
    job, events = request(project_id), []

    with pytest.raises(KeyError):
        run_clip_proposal(storage, object_storage, provider(), job, events.append)

    assert (events[-1].status, events[-1].error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.INTERNAL_ERROR)
    assert events[-1].error_message == ERROR_CLIP_PROPOSAL_INTERNAL
    assert not scratch_dir(storage, project_id, job).exists()


@pytest.fixture
def lecture(db, transcription, user):
    """A project of the signed-in user whose finished transcript is the synthetic lecture."""
    job, object_storage = transcription
    document = TranscriptDocument.model_validate_json(TRANSCRIPT.read_bytes())
    words = [word for segment in document.segments for word in segment.words]
    object_storage.objects[(str(job.project_id), TRANSCRIPT_KEY)] = TRANSCRIPT.read_bytes()
    counts = dict(
        segment_count=len(document.segments), word_count=len(words), aligned_word_count=sum(w.aligned for w in words)
    )
    apply_job_event(db, completed(job, **counts), lambda: object_storage)
    return own(db, str(job.project_id), user), object_storage


def test_requested_clips_are_proposed_end_to_end(client, lecture, dispatcher, storage, db):
    project_id, object_storage = lecture

    response = client.post(f"/projects/{project_id}/clips", json=OPTIONS.model_dump(mode="json"))
    [job_request] = dispatcher.requests
    final = run_clip_proposal(
        storage, object_storage, provider(), job_request, lambda event: apply_job_event(db, event, lambda: object_storage)
    )

    assert (response.status_code, final.status) == (202, JobStatusEnum.COMPLETED)
    body = client.get(f"/projects/{project_id}/clips").json()
    assert (body["job"]["status"], body["job"]["progress"]) == ("completed", 100.0)
    assert [(clip["position"], clip["status"]) for clip in body["clips"]] == [
        (0, "proposed"), (1, "proposed"), (2, "proposed"),
    ]
    assert body["clips"][0]["intervals"][0]["text"].startswith("Em 2024 a inflação")
    entries = db.scalars(select(AuditLog).where(AuditLog.project_id == uuid.UUID(project_id))).all()
    actions = Counter(entry.action for entry in entries)
    assert (
        actions[AuditAction.CLIP_PROPOSAL_REQUESTED],
        actions[AuditAction.TOPICS_GENERATED],
        actions[AuditAction.CLIP_PROPOSED],
        actions[AuditAction.CLIP_PROPOSAL_COMPLETED],
    ) == (1, 1, 3, 1)
    proposed = [entry.details for entry in entries if entry.action == AuditAction.CLIP_PROPOSED]
    assert all(details["rationale"] == "Argumento completo." and details["ai_generated"] for details in proposed)


@pytest.fixture
def ranking_on(monkeypatch):
    monkeypatch.setenv("CLIP_RANKING_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_ranking_rates_the_clips_and_orders_them_by_score(storage, object_storage, project_id, ranking_on):
    ratings = json.dumps({"ratings": [
        {"clip": number, "reason": "Porque sim.", "scores": {criterion: rating for criterion in ("completeness", "rigour", "standalone")}}
        for number, rating in enumerate((2, 5, 4))
    ]})
    llm_provider = FakeLLMProvider({
        PROMPT_TOPIC_SEGMENTATION: [TOPICS], PROMPT_CLIP_CANDIDATES: list(CANDIDATES), PROMPT_CLIP_RATING: [ratings],
    })

    final, events = run(storage, object_storage, llm_provider, request(project_id))

    assert final.status == JobStatusEnum.COMPLETED, final.error_message
    steps = [event.step for event in events[:-1] if event.step_progress == 0]
    assert steps == STEPS[:4] + [JobStepProcessingEnum.RANKING_CLIPS] + STEPS[4:]
    document = stored_document(object_storage, project_id, final)
    assert [clip.intervals[0].first_sentence for clip in document.clips] == [15, 33, 3]
    assert [clip.score for clip in document.clips] == [1.0, 0.75, 0.25]
    assert (final.output["llm_call_count"], PROMPT_CLIP_RATING in final.output["prompt_versions"]) == (5, True)


CRITERION = SubjectCriterion(counts=["alguém explica as causas da inflação"], does_not_count=["uma menção de passagem"])
SUBJECT_STEPS = STEPS[:2] + [JobStepProcessingEnum.UNDERSTANDING_REQUEST] + STEPS[2:]


def subject_candidates_reply(*candidates):
    return json.dumps({"candidates": [
        {
            "ranges": [{"first": first, "last": last}], "subject_reason": "Fala da inflação.",
            "subject_relevance": relevance, "title": "Excerto", "rationale": "Argumento completo.",
        }
        for first, last, relevance in candidates
    ]})


def subject_provider(criterion=(CRITERION.model_dump_json(),), ratings=()):
    return FakeLLMProvider({
        PROMPT_TOPIC_SEGMENTATION: [TOPICS],
        PROMPT_SUBJECT_CRITERION: list(criterion),
        PROMPT_CLIP_CANDIDATES: [
            subject_candidates_reply((3, 7, 5)), subject_candidates_reply((15, 19, 2)), subject_candidates_reply((33, 37, 4)),
        ],
        PROMPT_CLIP_RATING: list(ratings),
    })


def sent(llm_provider, prompt_name):
    return [item.messages[1].content for item in llm_provider.requests if item.prompt_name == prompt_name]


def test_a_subject_is_made_explicit_and_drops_the_candidates_off_it(storage, object_storage, project_id):
    llm_provider = subject_provider()

    final, events = run(storage, object_storage, llm_provider, request(project_id, options=SUBJECT_OPTIONS))

    assert final.status == JobStatusEnum.COMPLETED, final.error_message
    assert [event.step for event in events[:-1] if event.step_progress == 0] == SUBJECT_STEPS
    document = stored_document(object_storage, project_id, final)
    assert document.subject_criterion == CRITERION
    assert [clip.intervals[0].first_sentence for clip in document.clips] == [3, 33]
    assert [(item.topic_position, item.reason.value) for item in document.discarded] == [(1, "off_subject")]
    assert (final.output["candidate_count"], final.output["clip_count"]) == (3, 2)
    assert final.output["discarded_count"]["off_subject"] == 1
    assert all("- alguém explica as causas da inflação" in user for user in sent(llm_provider, PROMPT_CLIP_CANDIDATES))


def test_with_ranking_clips_rated_off_the_subject_are_dropped_too(storage, object_storage, project_id, ranking_on):
    ratings = json.dumps({"ratings": [
        {"clip": number, "reason": "Avaliado.", "scores": {"completeness": 4, "rigour": 4, "standalone": 4, "topic_match": match}}
        for number, match in enumerate((5, 2))
    ]})
    llm_provider = subject_provider(ratings=[ratings])

    final, _ = run(storage, object_storage, llm_provider, request(project_id, options=SUBJECT_OPTIONS))

    document = stored_document(object_storage, project_id, final)
    assert [clip.intervals[0].first_sentence for clip in document.clips] == [3]
    assert final.output["discarded_count"]["off_subject"] == 2
    assert "- uma menção de passagem" in sent(llm_provider, PROMPT_CLIP_RATING)[0]


def test_an_invalid_criterion_leaves_the_subject_alone(storage, object_storage, project_id):
    llm_provider = subject_provider(criterion=["not json"] * LLM_MAX_ATTEMPTS)

    final, _ = run(storage, object_storage, llm_provider, request(project_id, options=SUBJECT_OPTIONS))

    assert final.status == JobStatusEnum.COMPLETED, final.error_message
    assert stored_document(object_storage, project_id, final).subject_criterion is None
    assert all(
        "Subject: inflação\nWhat counts as the subject:\nnot specified" in user
        for user in sent(llm_provider, PROMPT_CLIP_CANDIDATES)
    )


def test_without_a_subject_no_criterion_is_asked(storage, object_storage, project_id):
    llm_provider = provider()

    final, _ = run(storage, object_storage, llm_provider, request(project_id))

    assert stored_document(object_storage, project_id, final).subject_criterion is None
    assert sent(llm_provider, PROMPT_SUBJECT_CRITERION) == []
