import asyncio
import logging
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.config import (
    ApplyOutcome,
    AuditAction,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    LicenseType,
    MediaAssetStatus,
    NotificationEventType,
    ProjectStatus,
    SourceType,
    get_settings,
)
from app.database.base import utc_now
from app.database.models import AuditLog, AuthSession, Job, MediaAsset, Project, UploadSession
from app.schemas.job import IngestionParams, JobUpdateEventSchema
from app.schemas.project import ProjectCreate
from app.services.auth.auth import create_session
from app.services.notifications.hub import NotificationHub
from app.services.projects.projects import create_project
from app.services.video.uploads import purge_expired_uploads, start_upload
from app.services.workflow import sweeper
from app.services.workflow.jobs import apply_job_event, create_ingestion_job, queue_job, sweep_stalled_jobs
from app.services.workflow.progress_hub import JobProgressHub
from app.services.workflow.sweeper import run_periodic_sweep, sweep_once
from in_memory_object_storage import InMemoryObjectStorage, UnavailableObjectStorage

SAMPLE_URL = "https://www.youtube.com/watch?v=9bZkp7q19f0"
TWO_HOURS = timedelta(hours=2)


@pytest.fixture
def object_storage():
    return InMemoryObjectStorage()


def make_project(db):
    return str(create_project(db, ProjectCreate(
        title="Debate",
        author="University of Aveiro",
        speakers=["Ana"],
        recording_date=date(2026, 10, 1),
        license_type=LicenseType.CREATIVE_COMMONS,
        copyright_notice="CC BY 4.0",
        licence_confirmed=True,
        authorship_confirmed=True,
    )).id)

def pending_job(db):
    project_id = make_project(db)
    return create_ingestion_job(db, project_id, IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL)

def queued_job(db):
    project_id = make_project(db)
    asset = MediaAsset(project_id=uuid.UUID(project_id), source_type=SourceType.URL, source_url=SAMPLE_URL, status=MediaAssetStatus.PROCESSING)
    db.add(asset)
    db.commit()
    return queue_job(db, create_ingestion_job(db, project_id, IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL, media_asset_id=asset.id))


def running_job(db, silent_for=timedelta(0), step=JobStepProcessingEnum.GENERATING_PROXY):
    job = queued_job(db)
    apply_job_event(db, JobUpdateEventSchema(
        job_id=job.id, status=JobStatusEnum.PROCESSING, step=step, step_progress=50, emitted_at=utc_now() - silent_for
    ))
    return job


def stored(db, job):
    db.expire_all()
    return db.get(Job, job.id)


def test_silent_job_is_failed_with_the_timeout_code(db):
    job = running_job(db, silent_for=TWO_HOURS)

    assert len(sweep_stalled_jobs(db)) == 1

    swept = stored(db, job)
    assert (swept.status, swept.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.TIMEOUT)
    assert "stopped reporting" in swept.error_message
    assert db.get(Project, job.project_id).status == ProjectStatus.INGESTION_FAILED
    assert db.get(MediaAsset, job.media_asset_id).status == MediaAssetStatus.FAILED
    entry = db.scalar(select(AuditLog).where(AuditLog.action == AuditAction.INGESTION_FAILED))
    assert entry.details["error_code"] == "timeout"


def test_job_that_keeps_reporting_is_left_alone(db):
    job = running_job(db, silent_for=timedelta(minutes=1))

    assert len(sweep_stalled_jobs(db)) == 0

    assert stored(db, job).status == JobStatusEnum.PROCESSING


def test_download_gets_a_longer_limit(db):
    job = running_job(db, silent_for=TWO_HOURS, step=JobStepProcessingEnum.DOWNLOADING_MEDIA)

    assert len(sweep_stalled_jobs(db)) == 0

    assert stored(db, job).status == JobStatusEnum.PROCESSING


def test_download_stalled_past_its_limit_is_failed(db):
    job = running_job(db, silent_for=timedelta(hours=6), step=JobStepProcessingEnum.DOWNLOADING_MEDIA)

    assert len(sweep_stalled_jobs(db)) == 1

    assert stored(db, job).error_code == JobErrorCodeEnum.TIMEOUT
    

def test_swept_job_no_longer_blocks_its_project(db):
    job = running_job(db, silent_for=TWO_HOURS)

    sweep_stalled_jobs(db)

    assert create_ingestion_job(db, str(job.project_id), IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL) is not None


def test_late_event_of_a_swept_job_is_ignored(db):
    job = running_job(db, silent_for=TWO_HOURS)
    sweep_stalled_jobs(db)

    result = apply_job_event(db, JobUpdateEventSchema(job_id=job.id, status=JobStatusEnum.PROCESSING, step_progress=90))

    assert result.outcome == ApplyOutcome.IGNORED
    assert stored(db, job).status == JobStatusEnum.FAILED


def open_upload(db, object_storage, expired):
    session = start_upload(db, object_storage, make_project(db), "Debate.mp4", 10, "video/mp4")
    if expired:
        session.expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    return session


def test_expired_upload_is_removed_with_its_chunks(db, object_storage):
    session = open_upload(db, object_storage, expired=True)
    session_id, asset_id = session.id, session.media_asset_id

    assert purge_expired_uploads(db, object_storage) == 1

    db.expire_all()
    assert object_storage.open_uploads == {}
    assert db.get(UploadSession, session_id) is None
    assert db.get(MediaAsset, asset_id) is None


def test_upload_in_progress_is_kept(db, object_storage):
    session = open_upload(db, object_storage, expired=False)

    assert purge_expired_uploads(db, object_storage) == 0

    assert len(object_storage.open_uploads) == 1
    assert db.get(UploadSession, session.id) is not None


def test_sweep_logs_what_it_did(session_factory, db, object_storage, caplog):
    running_job(db, silent_for=TWO_HOURS)
    open_upload(db, object_storage, expired=True)

    with caplog.at_level(logging.INFO, logger="app"):
        sweep_once(session_factory, lambda: object_storage)

    assert "1 stalled job(s), 1 abandoned upload(s)" in caplog.text


def test_a_storage_outage_does_not_hide_the_stalled_jobs(session_factory, db, object_storage, caplog):
    job_id = running_job(db, silent_for=TWO_HOURS).id
    session_id = open_upload(db, object_storage, expired=True).id

    stalled = sweep_once(session_factory, UnavailableObjectStorage)

    assert [update.job_id for update in stalled] == [job_id]
    assert "Abandoned uploads could not be removed" in caplog.text
    db.expire_all()
    assert db.get(UploadSession, session_id) is not None


def test_expired_sessions_are_deleted_and_live_ones_kept(session_factory, db, object_storage, user, caplog):
    live = create_session(db, user, authenticated_at=utc_now())
    expired = create_session(db, user, authenticated_at=utc_now())
    expired.session.expires_at = utc_now() - timedelta(seconds=1)
    db.commit()

    with caplog.at_level(logging.INFO, logger="app"):
        sweep_once(session_factory, lambda: object_storage)

    db.expire_all()
    assert db.scalars(select(AuthSession.id)).all() == [live.session.id]
    assert "1 expired session(s)" in caplog.text


def test_clients_watching_are_told_when_a_job_is_swept(session_factory, db, object_storage, monkeypatch):
    monkeypatch.setenv("SWEEP_INTERVAL_SECONDS", "0")
    get_settings.cache_clear()
    job = running_job(db, silent_for=TWO_HOURS)
    hub = JobProgressHub()

    async def run():
        with hub.watch(job.project_id) as updates:
            task = asyncio.create_task(run_periodic_sweep(session_factory, lambda: object_storage, hub))
            update = await asyncio.wait_for(updates.get(), 20)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return update

    try:
        update = asyncio.run(run())
    finally:
        get_settings.cache_clear()

    assert (update.job_id, update.status, update.error_code) == (job.id, JobStatusEnum.FAILED, JobErrorCodeEnum.TIMEOUT)


def test_the_owner_is_notified_when_a_job_is_swept(session_factory, db, object_storage, user, monkeypatch):
    monkeypatch.setenv("SWEEP_INTERVAL_SECONDS", "0")
    get_settings.cache_clear()
    job = running_job(db, silent_for=TWO_HOURS)
    db.get(Project, job.project_id).owner_id = user.id
    db.commit()
    notification_hub = NotificationHub()

    async def run():
        with notification_hub.watch(user.id) as events:
            task = asyncio.create_task(
                run_periodic_sweep(session_factory, lambda: object_storage, JobProgressHub(), notification_hub)
            )
            event = await asyncio.wait_for(events.get(), 20)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return event

    try:
        event = asyncio.run(run())
    finally:
        get_settings.cache_clear()

    assert (event.type, event.notification.outcome, event.notification.error_code) == (
        NotificationEventType.CREATED, JobStatusEnum.FAILED, JobErrorCodeEnum.TIMEOUT
    )


def test_periodic_sweep_survives_a_failed_round(monkeypatch, caplog):
    monkeypatch.setenv("SWEEP_INTERVAL_SECONDS", "0")
    get_settings.cache_clear()
    rounds = []

    def flaky_sweep(session_factory, storage):
        rounds.append(1)
        if len(rounds) == 1:
            raise ConnectionError("database restarting")
        return []

    monkeypatch.setattr(sweeper, "sweep_once", flaky_sweep)

    async def run():
        task = asyncio.create_task(run_periodic_sweep(None, None, JobProgressHub()))
        while len(rounds) < 3:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    try:
        asyncio.run(run())
    finally:
        get_settings.cache_clear()

    assert "sweep failed" in caplog.text

def test_recently_queued_job_not_swept(db):
    job = queued_job(db)
    job.updated_at = utc_now() - TWO_HOURS
    db.commit()
    
    assert len(sweep_stalled_jobs(db)) == 0
    assert stored(db, job).status == JobStatusEnum.QUEUED
    

def test_queued_job_stalled_past_limit_is_failed(db):
    job = queued_job(db)
    job.updated_at = utc_now() - timedelta(days=2)
    db.commit()
    
    assert len(sweep_stalled_jobs(db)) == 1
    swept = stored(db, job)
    
    assert (swept.status, swept.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.TIMEOUT)
    assert "never started" in swept.error_message
    assert create_ingestion_job(db, str(job.project_id), IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL) is not None


def test_recently_pending_job_not_swept(db):
    job = pending_job(db)
    job.updated_at = utc_now() - TWO_HOURS
    db.commit()

    assert len(sweep_stalled_jobs(db)) == 0
    assert stored(db, job).status == JobStatusEnum.PENDING


def test_pending_job_stalled_past_limit_is_failed(db):
    job = pending_job(db)
    job.updated_at = utc_now() - timedelta(days=2)
    db.commit()

    assert len(sweep_stalled_jobs(db)) == 1
    swept = stored(db, job)

    assert (swept.status, swept.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.TIMEOUT)
    assert "never started" in swept.error_message
    assert create_ingestion_job(db, str(job.project_id), IngestionParams(source_url=SAMPLE_URL), SAMPLE_URL) is not None


def audit_entry(db, age):
    entry = AuditLog(project_id=uuid.uuid4(), action=AuditAction.PROJECT_CREATED, created_at=utc_now() - age)
    db.add(entry)
    db.commit()
    return entry.id


def test_audit_entries_older_than_12_months_are_deleted(session_factory, db, object_storage, caplog):
    old = audit_entry(db, timedelta(days=400))
    recent = audit_entry(db, timedelta(days=330))

    with caplog.at_level(logging.INFO, logger="app"):
        sweep_once(session_factory, lambda: object_storage)

    remaining = set(db.scalars(select(AuditLog.id)))
    assert recent in remaining
    assert old not in remaining
    assert "1 expired audit entry(ies)" in caplog.text
