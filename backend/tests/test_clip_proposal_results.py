import pytest
from sqlalchemy import func, select

from app.core.config import (
    AuditAction,
    ClipStatusEnum,
    DiscardReasonEnum,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    ProjectStatus,
)
from app.database.models import AuditLog, Clip, Job, Project, Topic, Transcript
from app.schemas import clips as schema
from app.schemas.job import ClipProposalParams, JobUpdateEventSchema
from app.services.workflow.jobs import apply_job_event, create_clip_proposal_job, fail_job, queue_job
from test_submission import storage  # noqa: F401
from test_transcription_results import completed, transcription  # noqa: F401

PROMPT_VERSIONS = {"topic_segmentation": "3f9a1c2b7e4d", "clip_candidates": "a01b9e44c2f0"}
INTERVAL = {"first_sentence": 0, "last_sentence": 1, "first_word": 0, "last_word": 3, "start": 1.0, "end": 2.65}


@pytest.fixture
def transcript(db, transcription):
    job, object_storage = transcription
    apply_job_event(db, completed(job), lambda: object_storage)
    return db.scalar(select(Transcript)), object_storage


def start_job(db, transcript):
    params = ClipProposalParams(transcript_id=transcript.id, options=schema.ClipOptions())
    job = queue_job(db, create_clip_proposal_job(db, str(transcript.project_id), params, transcript.media_asset_id))
    apply_job_event(db, JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.PROCESSING, step=JobStepProcessingEnum.INITIALIZING, step_progress=0
    ))
    return job


def proposals(transcript, titles=("Porque desceu a inflação",)):
    return schema.ClipProposalDocument(
        transcript_id=transcript.id,
        options=schema.ClipOptions(),
        llm=schema.LLMInfo(provider="fake", model="fake-model"),
        prompt_versions=PROMPT_VERSIONS,
        topics=[schema.Topic(
            position=0, first_sentence=0, last_sentence=1, first_word=0, last_word=3, start=1.0, end=2.65,
            title="Abertura", summary="Saudação e tema da aula.",
        )],
        clips=[
            schema.ClipProposal(
                position=position, topic_position=0, title=title, rationale="Argumento completo.",
                intervals=[schema.SourceInterval(**INTERVAL)], duration_seconds=1.65,
            )
            for position, title in enumerate(titles)
        ],
        discarded=[schema.DiscardedCandidate(
            topic_position=0, ranges=[schema.SentenceRange(first=0, last=0)], reason=DiscardReasonEnum.TOO_SHORT
        )],
    )


def finish(db, job, object_storage, document):
    key = f"clips/{job.id}/proposals.json"
    object_storage.objects[(str(job.project_id), key)] = document.model_dump_json().encode()
    output = schema.ClipProposalOutput(
        proposals_key=key, transcript_id=document.transcript_id, topic_count=len(document.topics),
        candidate_count=len(document.clips) + len(document.discarded), clip_count=len(document.clips),
        discarded_count={DiscardReasonEnum.TOO_SHORT: len(document.discarded)}, llm=document.llm,
        prompt_versions=document.prompt_versions, llm_call_count=2, llm_seconds=3.5,
    )
    event = JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.COMPLETED, step_progress=100, output=output.model_dump(mode="json")
    )
    apply_job_event(db, event, lambda: object_storage)


def audits(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action)).all()


def test_completed_proposals_are_stored_as_proposed_clips(db, transcript):
    stored, object_storage = transcript
    job = start_job(db, stored)

    finish(db, job, object_storage, proposals(stored))

    topic = db.scalar(select(Topic))
    assert (topic.transcript_id, topic.job_id, topic.title, topic.start_seconds, topic.prompt_version) == (
        stored.id, job.id, "Abertura", 1.0, "3f9a1c2b7e4d"
    )
    [clip] = db.scalars(select(Clip)).all()
    assert (clip.status, clip.topic_id, clip.job_id, clip.transcript_id) == (ClipStatusEnum.PROPOSED, topic.id, job.id, stored.id)
    assert (clip.intervals, clip.warnings, clip.score, clip.score_breakdown) == ([INTERVAL], [], None, None)
    assert (clip.ai_generated, clip.llm_provider, clip.llm_model, clip.prompt_versions) == (True, "fake", "fake-model", PROMPT_VERSIONS)
    assert clip.options == schema.ClipOptions().model_dump(mode="json")
    assert db.get(Project, stored.project_id).status == ProjectStatus.TRANSCRIBED


def test_every_proposed_clip_is_audited_with_its_rationale(db, transcript):
    stored, object_storage = transcript
    job = start_job(db, stored)

    finish(db, job, object_storage, proposals(stored, titles=("Primeiro", "Segundo")))

    [topics] = audits(db, AuditAction.TOPICS_GENERATED)
    assert topics.details == {
        "job_id": str(job.id), "topic_count": 1, "llm_provider": "fake", "llm_model": "fake-model",
        "prompt_version": "3f9a1c2b7e4d",
    }
    proposed = audits(db, AuditAction.CLIP_PROPOSED)
    assert {entry.details["clip_id"] for entry in proposed} == {str(clip_id) for clip_id in db.scalars(select(Clip.id))}
    assert {entry.details["title"] for entry in proposed} == {"Primeiro", "Segundo"}
    assert {key: value for key, value in proposed[0].details.items() if key not in ("clip_id", "title")} == {
        "job_id": str(job.id), "rationale": "Argumento completo.", "intervals": [INTERVAL], "warnings": [],
        "score": None, "llm_provider": "fake", "llm_model": "fake-model", "prompt_versions": PROMPT_VERSIONS,
        "ai_generated": True,
    }
    [done] = audits(db, AuditAction.CLIP_PROPOSAL_COMPLETED)
    assert done.details == {"job_id": str(job.id), "clip_count": 2, "discarded_count": {"too_short": 1}}
    assert all(entry.actor_hash is None for entry in [topics, *proposed, done])


def test_new_proposals_replace_the_previous_ones_but_keep_approved_clips(db, transcript):
    stored, object_storage = transcript
    first = start_job(db, stored)
    finish(db, first, object_storage, proposals(stored, titles=("Aprovado", "Rejeitado", "Por rever")))
    statuses = {"Aprovado": ClipStatusEnum.APPROVED, "Rejeitado": ClipStatusEnum.REJECTED}
    for clip in db.scalars(select(Clip)):
        clip.status = statuses.get(clip.title, clip.status)
    db.commit()

    second = start_job(db, stored)
    finish(db, second, object_storage, proposals(stored, titles=("Novo",)))

    db.expire_all()
    clips = {clip.title: clip for clip in db.scalars(select(Clip))}
    assert set(clips) == {"Aprovado", "Novo"}
    assert clips["Aprovado"].topic_id is None
    assert clips["Novo"].status == ClipStatusEnum.PROPOSED
    assert db.scalar(select(func.count()).select_from(Topic)) == 1
    assert db.scalar(select(Topic.job_id)) == second.id


def test_proposals_for_a_transcript_that_no_longer_exists_are_dropped(db, transcript):
    stored, object_storage = transcript
    job = start_job(db, stored)
    document = proposals(stored)
    db.delete(stored)
    db.commit()

    finish(db, job, object_storage, document)

    assert db.scalar(select(func.count()).select_from(Clip)) == 0
    assert audits(db, AuditAction.CLIP_PROPOSED) == []
    assert db.get(Job, job.id).status == JobStatusEnum.COMPLETED


def test_a_failed_proposal_is_audited(db, transcript):
    stored, _ = transcript
    job = start_job(db, stored)

    apply_job_event(db, JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.FAILED, step_progress=0,
        error_code=JobErrorCodeEnum.MODEL_UNAVAILABLE, error_message="Ollama is down",
    ))

    [entry] = audits(db, AuditAction.CLIP_PROPOSAL_FAILED)
    assert entry.details == {"job_id": str(job.id), "error_code": "model_unavailable"}


def test_a_job_failed_by_the_api_is_audited_too(db, transcript):
    stored, _ = transcript
    job = start_job(db, stored)

    fail_job(db, job, JobErrorCodeEnum.TIMEOUT, "stalled")

    [entry] = audits(db, AuditAction.CLIP_PROPOSAL_FAILED)
    assert entry.details == {"job_id": str(job.id), "error_code": "timeout"}


def test_the_subject_criterion_is_audited_with_the_completed_proposals(db, transcript):
    stored, object_storage = transcript
    job = start_job(db, stored)
    criterion = schema.SubjectCriterion(
        counts=["um aluno descreve a sua experiência"], does_not_count=["o diretor descreve o curso"]
    )

    finish(db, job, object_storage, proposals(stored).model_copy(update={"subject_criterion": criterion}))

    [done] = audits(db, AuditAction.CLIP_PROPOSAL_COMPLETED)
    assert done.details["subject_criterion"] == {
        "counts": ["um aluno descreve a sua experiência"], "does_not_count": ["o diretor descreve o curso"],
    }

