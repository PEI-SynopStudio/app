import uuid
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import (
    AuditAction,
    ClipStatusEnum,
    DiarizationStatusEnum,
    JobStatusEnum,
    JobTypeEnum,
    LicenseType,
    MediaAssetStatus,
    ProjectStatus,
    SourceType,
)
from app.database.base import utc_now
from app.database.models import (
    AudioTrack,
    AuditLog,
    Clip,
    Job,
    MediaAsset,
    Project,
    Topic,
    Transcript,
    TranscriptSegment,
    TranscriptSpeaker,
    TranscriptWord,
    UploadSession,
    User,
)


def make_project():
    return Project(
        title="Debate",
        author="University of Aveiro",
        speakers=["Ana", "Rui"],
        recording_date=date(2026, 10, 1),
        license_type=LicenseType.CREATIVE_COMMONS,
        copyright_notice="CC BY 4.0",
        licence_confirmed=True,
        authorship_confirmed=True,
    )


def make_asset(project):
    return MediaAsset(
        project=project, source_type=SourceType.UPLOAD, file_name="debate.mp4", status=MediaAssetStatus.PROCESSING
    )


def make_track(asset):
    return AudioTrack(media_asset=asset, sample_rate=16000, channels=1, format="wav", storage_key="audio/audio.wav")


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_project_keeps_the_fr01_metadata(db):
    project = make_project()
    db.add(project)
    db.commit()
    db.expire_all()

    stored = db.get(Project, project.id)
    assert stored.speakers == ["Ana", "Rui"]
    assert stored.recording_date == date(2026, 10, 1)
    assert stored.status == ProjectStatus.DRAFT
    assert stored.owner_id is None

def test_a_project_owner_must_be_an_existing_account(db):
    project = make_project()
    project.owner_id = uuid.uuid4()
    db.add(project)

    with pytest.raises(IntegrityError):
        db.commit()


def test_an_account_that_still_owns_projects_cannot_be_deleted(db, user):
    """Account deletion goes through delete_project first, so the videos leave the object storage too."""
    project = make_project()
    project.owner_id = user.id
    db.add(project)
    db.commit()

    db.delete(db.get(User, user.id))

    with pytest.raises(IntegrityError):
        db.commit()


def test_enums_are_stored_by_value(db):
    db.add(make_project())
    db.commit()

    row = db.execute(text("SELECT status, license_type FROM projects")).one()
    assert tuple(row) == ("draft", "creative_commons")


def test_timestamps_are_timezone_aware(db):
    project = make_project()
    db.add(project)
    db.commit()
    db.expire_all()

    assert db.get(Project, project.id).created_at.tzinfo is not None


def test_a_media_asset_has_only_one_audio_track(db):
    asset = make_asset(make_project())
    db.add(make_track(asset))
    db.commit()

    db.add(AudioTrack(media_asset_id=asset.id, sample_rate=16000, channels=1, format="wav", storage_key="other.wav"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_a_project_removes_its_media(db):
    project = make_project()
    db.add(make_track(make_asset(project)))
    db.commit()
    db.expire_all()

    db.delete(project)
    db.commit()

    assert (count(db, Project), count(db, MediaAsset), count(db, AudioTrack)) == (0, 0, 0)


def saved_project(db):
    project = make_project()
    db.add(project)
    db.commit()
    return project


def saved_asset(db, project):
    asset = make_asset(project)
    db.add(asset)
    db.commit()
    return asset


def make_job(project, **kwargs):
    kwargs.setdefault("job_type", JobTypeEnum.INGESTION)
    return Job(project_id=project.id, parameters={}, **kwargs)


def make_upload(project, asset):
    return UploadSession(
        project_id=project.id,
        media_asset_id=asset.id,
        file_name="debate.mp4",
        size_bytes=10,
        chunk_size=4,
        total_chunks=3,
        staged_file="session.mp4",
        storage_upload_id="storage-upload",
        expires_at=utc_now(),
    )


def make_audit_entry(project):
    return AuditLog(project_id=project.id, action=AuditAction.PROJECT_CREATED)


def test_a_project_has_only_one_active_ingestion(db):
    project = saved_project(db)
    db.add(make_job(project))
    db.commit()

    db.add(make_job(project, status=JobStatusEnum.QUEUED))
    with pytest.raises(IntegrityError):
        db.commit()


def test_a_finished_ingestion_allows_a_new_one(db):
    project = saved_project(db)
    db.add(make_job(project, status=JobStatusEnum.FAILED))
    db.commit()

    db.add(make_job(project))
    db.commit()

    assert count(db, Job) == 2


def test_ingestion_and_transcription_limits_are_separate(db):
    project = saved_project(db)
    db.add_all([make_job(project), make_job(project, job_type=JobTypeEnum.TRANSCRIPTION)])
    db.commit()

    assert count(db, Job) == 2


def test_a_project_has_only_one_active_transcription(db):
    project = saved_project(db)
    db.add(make_job(project, job_type=JobTypeEnum.TRANSCRIPTION))
    db.commit()

    db.add(make_job(project, job_type=JobTypeEnum.TRANSCRIPTION, status=JobStatusEnum.QUEUED))
    with pytest.raises(IntegrityError):
        db.commit()


def test_job_exposes_the_id_expected_by_the_api(db):
    job = make_job(saved_project(db))
    db.add(job)
    db.commit()

    assert job.job_id == job.id


def test_deleting_a_media_asset_keeps_the_job_history(db):
    project = saved_project(db)
    asset = saved_asset(db, project)
    job = make_job(project, media_asset_id=asset.id, status=JobStatusEnum.COMPLETED)
    db.add(job)
    db.commit()
    db.expire_all()

    db.delete(db.get(MediaAsset, asset.id))
    db.commit()
    db.expire_all()

    assert db.get(Job, job.id).media_asset_id is None


def test_deleting_a_project_keeps_only_the_audit_log(db):
    project = saved_project(db)
    asset = saved_asset(db, project)
    db.add_all([make_job(project), make_upload(project, asset), make_audit_entry(project)])
    db.commit()
    db.expire_all()

    db.delete(project)
    db.commit()

    assert (count(db, Job), count(db, UploadSession), count(db, AuditLog)) == (0, 0, 1)


def test_audit_entries_cannot_be_changed(db):
    entry = make_audit_entry(saved_project(db))
    db.add(entry)
    db.commit()

    entry.details = {"changed": True}
    with pytest.raises(RuntimeError, match="cannot be changed"):
        db.commit()


def test_audit_entries_cannot_be_deleted(db):
    entry = make_audit_entry(saved_project(db))
    db.add(entry)
    db.commit()

    db.delete(entry)
    with pytest.raises(RuntimeError, match="cannot be changed"):
        db.commit()


def make_transcript(project, asset, words=("Bom", "dia")):
    transcript = Transcript(
        id=uuid.uuid4(),
        project_id=project.id,
        media_asset_id=asset.id,
        language="pt",
        model_name="large-v3-turbo",
        model_revision="a" * 40,
        alignment_model_name="wav2vec2",
        alignment_model_revision="b" * 40,
        parameters={"beam_size": 5},
        time_offset_seconds=0.0,
        storage_key="transcript/transcript.json",
        segment_count=1,
        word_count=len(words),
        aligned_word_count=len(words),
    )
    segment = TranscriptSegment(
        position=0, text=" ".join(words), start_seconds=0.0, end_seconds=1.0, confidence=0.9,
        avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.1, temperature=0.0,
    )
    segment.words = [
        TranscriptWord(
            transcript_id=transcript.id, position=index, text=text, start_seconds=index * 0.5,
            end_seconds=index * 0.5 + 0.4, confidence=0.9, aligned=True,
        )
        for index, text in enumerate(words)
    ]
    transcript.segments = [segment]
    return transcript


def test_transcript_keeps_its_segments_and_words_in_order(db):
    project = saved_project(db)
    transcript = make_transcript(project, saved_asset(db, project), words=("Bom", "dia", "a", "todos"))
    db.add(transcript)
    db.commit()
    db.expire_all()

    stored = db.get(Transcript, transcript.id)
    assert stored.ai_generated is True
    assert [word.text for word in stored.segments[0].words] == ["Bom", "dia", "a", "todos"]


def test_a_media_asset_has_only_one_transcript(db):
    project = saved_project(db)
    asset = saved_asset(db, project)
    db.add(make_transcript(project, asset))
    db.commit()

    db.add(make_transcript(project, asset))
    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_a_media_asset_removes_its_transcript(db):
    project = saved_project(db)
    asset = saved_asset(db, project)
    db.add(make_transcript(project, asset))
    db.commit()

    db.delete(asset)
    db.commit()

    assert (count(db, Transcript), count(db, TranscriptSegment), count(db, TranscriptWord)) == (0, 0, 0)


def test_two_words_of_a_transcript_cannot_share_a_position(db):
    project = saved_project(db)
    transcript = make_transcript(project, saved_asset(db, project))
    transcript.segments[0].words[1].position = 0
    db.add(transcript)

    with pytest.raises(IntegrityError):
        db.commit()


def saved_transcript(db, project):
    transcript = make_transcript(project, saved_asset(db, project))
    db.add(transcript)
    db.commit()
    return transcript


def make_topic(project, transcript, position=0):
    return Topic(
        project_id=project.id, transcript_id=transcript.id, position=position, first_sentence=0, last_sentence=9,
        first_word=0, last_word=99, start_seconds=0.0, end_seconds=60.0, title="Inflação",
        summary="Causas da descida da inflação.", llm_provider="fake", llm_model="fake-model",
        prompt_version="3f9a1c2b7e4d",
    )


def make_clip(project, transcript, topic=None):
    return Clip(
        project_id=project.id, transcript_id=transcript.id, topic_id=topic.id if topic else None, position=0,
        title="Porque desceu a inflação", rationale="Argumento completo.",
        intervals=[{"first_sentence": 3, "last_sentence": 5, "first_word": 30, "last_word": 59, "start": 12.0, "end": 40.0}],
        duration_seconds=28.0, warnings=[], options={"min_duration_seconds": 15, "max_duration_seconds": 60},
        llm_provider="fake", llm_model="fake-model", prompt_versions={"clip_candidates": "a01b9e44c2f0"},
    )


def test_a_project_has_only_one_active_clip_proposal(db):
    project = saved_project(db)
    db.add(make_job(project, job_type=JobTypeEnum.CLIP_PROPOSAL))
    db.commit()

    db.add(make_job(project, job_type=JobTypeEnum.CLIP_PROPOSAL, status=JobStatusEnum.QUEUED))
    with pytest.raises(IntegrityError):
        db.commit()


def test_a_new_clip_is_proposed_and_labelled_as_ai_generated(db):
    project = saved_project(db)
    clip = make_clip(project, saved_transcript(db, project))
    db.add(clip)
    db.commit()
    db.expire_all()

    stored = db.get(Clip, clip.id)
    assert (stored.status, stored.ai_generated, stored.reviewed_at) == (ClipStatusEnum.PROPOSED, True, None)
    assert db.scalar(text("SELECT score_breakdown IS NULL FROM clips")) is True


def test_two_topics_of_a_transcript_cannot_share_a_position(db):
    project = saved_project(db)
    transcript = saved_transcript(db, project)
    db.add_all([make_topic(project, transcript), make_topic(project, transcript)])

    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_a_topic_keeps_its_clips(db):
    project = saved_project(db)
    transcript = saved_transcript(db, project)
    topic = make_topic(project, transcript)
    db.add(topic)
    db.commit()
    clip = make_clip(project, transcript, topic)
    db.add(clip)
    db.commit()

    db.delete(topic)
    db.commit()
    db.expire_all()

    assert db.get(Clip, clip.id).topic_id is None


def test_deleting_a_project_removes_its_topics_and_clips(db):
    project = saved_project(db)
    transcript = saved_transcript(db, project)
    topic = make_topic(project, transcript)
    db.add(topic)
    db.commit()
    db.add(make_clip(project, transcript, topic))
    db.commit()
    db.expire_all()

    db.delete(db.get(Project, project.id))
    db.commit()

    assert (count(db, Topic), count(db, Clip)) == (0, 0)


def test_a_new_transcript_is_not_diarized(db):
    project = saved_project(db)
    transcript = saved_transcript(db, project)
    db.expire_all()

    stored = db.get(Transcript, transcript.id)
    assert (stored.diarization_status, stored.speaker_count, stored.speakers) == (DiarizationStatusEnum.DISABLED, 0, [])


def test_a_speaker_label_appears_once_per_transcript(db):
    transcript = saved_transcript(db, saved_project(db))
    db.add_all([
        TranscriptSpeaker(transcript_id=transcript.id, label="SPEAKER_01", position=0, word_count=2),
        TranscriptSpeaker(transcript_id=transcript.id, label="SPEAKER_01", position=1, word_count=1),
    ])

    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_a_transcript_removes_its_speakers(db):
    transcript = saved_transcript(db, saved_project(db))
    db.add(TranscriptSpeaker(transcript_id=transcript.id, label="SPEAKER_01", position=0, word_count=2))
    db.commit()

    db.delete(transcript)
    db.commit()

    assert count(db, TranscriptSpeaker) == 0
