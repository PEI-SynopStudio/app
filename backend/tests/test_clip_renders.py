import pytest
from sqlalchemy import select

from app.core.config import (
    AuditAction,
    CaptionStyle,
    ClipStatusEnum,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    JobTypeEnum,
)
from app.database.models import AuditLog, Clip, ClipRender, Job, MediaAsset, Project, Transcript
from app.schemas.clip_api import ClipStatusUpdate
from app.schemas.job import ClipRenderParams, IngestionParams, JobUpdateEventSchema
from app.schemas.render import ClipRenderOutput, RenderedFile, RenderedPart, RenderPart, RenderSubtitles
from app.schemas.subtitles import SubtitleCue
from app.services.auth.auth import actor_hash
from app.services.clips.clips import review_clip
from app.services.clips.renders import ClipNotApprovedError, request_clip_render
from app.services.projects.projects import LicenceNotConfirmedError, delete_project
from app.services.workflow.jobs import (
    ClipRenderAlreadyRunningError,
    apply_job_event,
    create_ingestion_job,
    fail_job,
)
from app.services.workflow.submission import submit_url_ingestion
from test_clip_proposal_results import finish, proposals, start_job, transcript  # noqa: F401
from test_submission import dispatcher, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401

APPROVE = ClipStatusUpdate(status=ClipStatusEnum.APPROVED)
REJECT = ClipStatusUpdate(status=ClipStatusEnum.REJECTED)
# The synthetic transcript: "Bom" 1.0–1.3, "dia." 1.35–1.65, "Em" 2.0–2.3, "2024." 2.35–2.65.
WORDS_1_TO_2 = {"first_sentence": 0, "last_sentence": 1, "first_word": 1, "last_word": 2, "start": 1.35, "end": 2.3}


@pytest.fixture
def approved(db, transcript, user):
    """An approved clip of the whole transcript (1.0–2.65 s) in a project of the user, and the object storage."""
    stored, object_storage = transcript
    finish(db, start_job(db, stored), object_storage, proposals(stored))
    clip = db.scalar(select(Clip))
    db.get(Project, clip.project_id).owner_id = user.id
    review_clip(db, object_storage, str(clip.project_id), str(clip.id), APPROVE, actor=user)
    return clip, object_storage


def request(db, clip, object_storage, dispatcher, user=None):
    return request_clip_render(db, object_storage, dispatcher, str(clip.project_id), str(clip.id), actor=user)


def complete(db, job, object_storage):
    """The worker's events up to completed, with both files in the object storage."""
    apply_job_event(db, JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.PROCESSING, step=JobStepProcessingEnum.RENDERING_CLIP, step_progress=0
    ))
    params = ClipRenderParams.model_validate(job.parameters)
    files = []
    for ratio, name in (("16:9", "landscape.mp4"), ("9:16", "portrait.mp4")):
        key = f"renders/{params.clip_id}/{job.id}/{name}"
        object_storage.objects[(str(job.project_id), key)] = b"mp4"
        files.append(RenderedFile(
            aspect_ratio=ratio, key=key, width=1920, height=1080, frame_rate=25.0, duration_seconds=1.85, size_bytes=3
        ))
    parts = [RenderedPart(start=part.start, end=part.end, output_start=0.0) for part in params.parts]
    output = ClipRenderOutput(clip_id=params.clip_id, files=files, parts=parts)
    apply_job_event(db, JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.COMPLETED, step_progress=100, output=output.model_dump(mode="json")
    ), lambda: object_storage)
    return [file.key for file in files]


def render_keys(object_storage):
    return sorted(key for _, key in object_storage.objects if key.startswith("renders/"))


def audits(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action)).all()


def test_an_approved_clip_is_queued_for_render_with_its_padded_parts(db, approved, dispatcher, user):
    clip, object_storage = approved

    job = request(db, clip, object_storage, dispatcher, user)

    [message] = dispatcher.requests
    transcript = db.get(Transcript, clip.transcript_id)
    assert (job.job_type, job.status, job.media_asset_id) == (
        JobTypeEnum.CLIP_RENDER, JobStatusEnum.QUEUED, transcript.media_asset_id
    )
    assert message.parameters.clip_id == clip.id
    assert message.parameters.parts == [RenderPart(start=0.9, end=2.75)]
    assert (message.source_key, message.time_offset_seconds) == ("source/old.mp4", 0.0)
    assert db.get(ClipRender, clip.id).job_id == job.id
    [entry] = audits(db, AuditAction.CLIP_RENDER_REQUESTED)
    assert entry.details["parts"] == [{"start": 0.9, "end": 2.75}]
    assert (entry.details["job_id"], entry.actor_hash) == (str(job.id), actor_hash(user.id))

def test_the_job_has_the_subtitles_of_the_projects_caption_style(db, approved, dispatcher):
    clip, object_storage = approved
    db.get(Project, clip.project_id).caption_style = CaptionStyle.BOXED
    db.commit()

    request(db, clip, object_storage, dispatcher)

    assert dispatcher.requests[0].parameters.subtitles == RenderSubtitles(
        style=CaptionStyle.BOXED,
        cues=[
            SubtitleCue(start=0.1, end=0.75, lines=["Bom dia."]),
            SubtitleCue(start=1.1, end=1.75, lines=["Em 2024."]),
        ],
    )
    [entry] = audits(db, AuditAction.CLIP_RENDER_REQUESTED)
    assert entry.details["subtitles_style"] == "boxed"


def test_the_subtitles_of_a_later_part_start_where_the_earlier_parts_end(db, approved, dispatcher):
    clip, object_storage = approved
    clip.intervals = [
        {"first_sentence": 0, "last_sentence": 0, "first_word": 0, "last_word": 1, "start": 1.0, "end": 1.65},
        {"first_sentence": 1, "last_sentence": 1, "first_word": 2, "last_word": 3, "start": 2.0, "end": 2.65},
    ]
    db.commit()

    request(db, clip, object_storage, dispatcher)

    parameters = dispatcher.requests[0].parameters
    assert parameters.parts == [RenderPart(start=0.9, end=1.75), RenderPart(start=1.9, end=2.75)]
    assert parameters.subtitles.cues == [
        SubtitleCue(start=0.1, end=0.75, lines=["Bom dia."]),
        SubtitleCue(start=0.95, end=1.6, lines=["Em 2024."]),
    ]


def test_a_project_without_subtitles_renders_none(db, approved, dispatcher):
    clip, object_storage = approved
    db.get(Project, clip.project_id).caption_style = None
    db.commit()

    request(db, clip, object_storage, dispatcher)

    assert dispatcher.requests[0].parameters.subtitles is None
    [entry] = audits(db, AuditAction.CLIP_RENDER_REQUESTED)
    assert entry.details["subtitles_style"] is None


def test_padding_takes_at_most_half_of_the_pause_to_a_word_left_out(db, approved, dispatcher):
    clip, object_storage = approved
    clip.intervals = [WORDS_1_TO_2]
    db.commit()

    request(db, clip, object_storage, dispatcher)

    assert dispatcher.requests[0].parameters.parts == [RenderPart(start=1.325, end=2.325)]


def test_padding_stays_inside_the_video(db, approved, dispatcher):
    clip, object_storage = approved
    db.get(MediaAsset, db.get(Transcript, clip.transcript_id).media_asset_id).duration_seconds = 2.7
    db.commit()

    request(db, clip, object_storage, dispatcher)

    assert dispatcher.requests[0].parameters.parts == [RenderPart(start=0.9, end=2.7)]


@pytest.mark.parametrize("update", [None, REJECT])
def test_only_approved_clips_are_rendered(db, approved, dispatcher, update):
    clip, object_storage = approved
    if update is None:
        clip.status = ClipStatusEnum.PROPOSED
        db.commit()
    else:
        review_clip(db, object_storage, str(clip.project_id), str(clip.id), update)

    with pytest.raises(ClipNotApprovedError):
        request(db, clip, object_storage, dispatcher)

    assert dispatcher.requests == []
    assert db.scalar(select(Job).where(Job.job_type == JobTypeEnum.CLIP_RENDER)) is None


def test_a_clip_renders_once_at_a_time(db, approved, dispatcher):
    clip, object_storage = approved
    request(db, clip, object_storage, dispatcher)

    with pytest.raises(ClipRenderAlreadyRunningError):
        request(db, clip, object_storage, dispatcher)


def test_rendering_needs_a_confirmed_licence(db, approved, dispatcher):
    clip, object_storage = approved
    db.get(Project, clip.project_id).licence_confirmed = False
    db.commit()

    with pytest.raises(LicenceNotConfirmedError):
        request(db, clip, object_storage, dispatcher)


def test_a_completed_render_keeps_its_files_and_is_audited(db, approved, dispatcher):
    clip, object_storage = approved
    job = request(db, clip, object_storage, dispatcher)

    keys = complete(db, job, object_storage)

    render = db.get(ClipRender, clip.id)
    assert [file["key"] for file in render.files] == keys
    assert render.parts == [{"start": 0.9, "end": 2.75, "output_start": 0.0}]
    assert render.rendered_at is not None
    [entry] = audits(db, AuditAction.CLIP_RENDER_COMPLETED)
    assert [file["key"] for file in entry.details["files"]] == keys
    assert entry.actor_hash is None


def test_a_new_render_replaces_the_files_of_the_previous_one(db, approved, dispatcher):
    clip, object_storage = approved
    old_keys = complete(db, request(db, clip, object_storage, dispatcher), object_storage)

    new_keys = complete(db, request(db, clip, object_storage, dispatcher), object_storage)

    assert render_keys(object_storage) == sorted(new_keys)
    assert not set(old_keys) & set(new_keys)


def test_a_render_that_ends_after_the_clip_was_rejected_is_discarded(db, approved, dispatcher, user):
    clip, object_storage = approved
    job = request(db, clip, object_storage, dispatcher)
    review_clip(db, object_storage, str(clip.project_id), str(clip.id), REJECT, actor=user)

    keys = complete(db, job, object_storage)

    assert render_keys(object_storage) == []
    assert db.get(ClipRender, clip.id).files is None
    [entry] = audits(db, AuditAction.CLIP_RENDER_DISCARDED)
    assert (entry.details["keys"], entry.actor_hash) == (keys, None)


def test_a_render_whose_clip_intervals_changed_is_discarded(db, approved, dispatcher):
    clip, object_storage = approved
    job = request(db, clip, object_storage, dispatcher)
    clip.intervals = [WORDS_1_TO_2]
    db.commit()

    complete(db, job, object_storage)

    assert render_keys(object_storage) == []
    assert len(audits(db, AuditAction.CLIP_RENDER_DISCARDED)) == 1


def test_rejecting_an_approved_clip_removes_its_files(db, approved, dispatcher, user):
    clip, object_storage = approved
    keys = complete(db, request(db, clip, object_storage, dispatcher), object_storage)

    review_clip(db, object_storage, str(clip.project_id), str(clip.id), REJECT, actor=user)

    assert render_keys(object_storage) == []
    render = db.get(ClipRender, clip.id)
    assert (render.files, render.parts, render.rendered_at) == (None, None, None)
    [entry] = audits(db, AuditAction.CLIP_RENDER_DISCARDED)
    assert (entry.details["keys"], entry.actor_hash) == (keys, actor_hash(user.id))


def test_a_failed_render_is_audited(db, approved, dispatcher):
    clip, object_storage = approved
    job = request(db, clip, object_storage, dispatcher)

    fail_job(db, job, JobErrorCodeEnum.TIMEOUT, "stalled")

    [entry] = audits(db, AuditAction.CLIP_RENDER_FAILED)
    assert entry.details == {"clip_id": str(clip.id), "job_id": str(job.id), "error_code": "timeout"}


def test_the_video_cannot_be_replaced_while_a_clip_renders(db, approved, dispatcher):
    clip, object_storage = approved
    request(db, clip, object_storage, dispatcher)

    with pytest.raises(ClipRenderAlreadyRunningError):
        create_ingestion_job(
            db, str(clip.project_id), IngestionParams(source_url="https://youtu.be/abc"), "https://youtu.be/abc"
        )


def test_a_new_video_removes_the_rendered_clips(db, approved, dispatcher, storage):
    clip, object_storage = approved
    complete(db, request(db, clip, object_storage, dispatcher), object_storage)

    submit_url_ingestion(db, storage, object_storage, dispatcher, str(clip.project_id), "https://youtu.be/abc", None, None)

    assert render_keys(object_storage) == []
    assert db.scalar(select(ClipRender)) is None


def test_deleting_the_project_removes_its_renders(db, approved, dispatcher, storage):
    clip, object_storage = approved
    complete(db, request(db, clip, object_storage, dispatcher), object_storage)

    delete_project(db, storage, object_storage, str(clip.project_id))

    assert render_keys(object_storage) == []
    assert db.scalar(select(ClipRender)) is None
