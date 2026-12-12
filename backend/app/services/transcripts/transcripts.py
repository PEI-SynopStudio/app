from typing import Optional, Union

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import (
    AUDIT_DETAIL_NEW_NAME,
    AUDIT_DETAIL_NEW_TEXT,
    AUDIT_DETAIL_OLD_NAME,
    AUDIT_DETAIL_OLD_TEXT,
    AUDIT_DETAIL_SPEAKER_LABEL,
    AUDIT_DETAIL_TRANSCRIPT_ID,
    AUDIT_DETAIL_WORD_POSITION,
    ERROR_MEDIA_NOT_READY,
    ERROR_TRANSCRIPT_ALREADY_EXISTS,
    ERROR_TRANSCRIPT_NOT_FOUND,
    ERROR_TRANSCRIPT_RANGE,
    ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN,
    ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND,
    ERROR_TRANSCRIPT_WORD_NOT_FOUND,
    SENTENCE_WORD_SEPARATOR,
    AuditAction,
    MediaAssetStatus,
    get_settings,
)
from app.core.exceptions import ConflictError
from app.database.models import (
    Job,
    MediaAsset,
    Project,
    Transcript,
    TranscriptSegment,
    TranscriptSpeaker,
    TranscriptWord,
    User,
)
from app.schemas import transcript as schema
from app.schemas import transcript_api
from app.schemas.clips import Sentence
from app.services.audit.audit import record_audit
from app.services.clips.sentences import build_sentences
from app.services.projects.projects import get_project
from app.services.video.playback import MediaNotReadyError
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.submission import submit_transcription


class TranscriptNotFoundError(LookupError):
    pass


class TranscriptAlreadyExistsError(Exception):
    pass


class TranscriptWordNotFoundError(LookupError):
    pass


class TranscriptSpeakerNotFoundError(LookupError):
    pass


class TranscriptSpeakerNameTakenError(ConflictError):
    pass


def read_transcript(
    db: Session, project_id: str, start: Optional[float] = None, end: Optional[float] = None
) -> transcript_api.TranscriptResponse:
    """start/end filter segments and sentences; the speakers list stays whole, since any word may point to it."""
    if start is not None and end is not None and end <= start:
        raise ValueError(ERROR_TRANSCRIPT_RANGE)
    transcript = _latest_transcript(db, get_project(db, project_id))

    query = (
        select(TranscriptSegment)
        .where(TranscriptSegment.transcript_id == transcript.id)
        .options(selectinload(TranscriptSegment.words))
        .order_by(TranscriptSegment.position)
    )
    segments = [_segment(segment) for segment in db.scalars(query)]
    sentences = build_sentences(schema.TranscriptDocument(language=transcript.language, segments=segments))
    return transcript_api.TranscriptResponse(
        **schema.TranscriptMetadata.model_validate(transcript).model_dump(),
        diarization_status=transcript.diarization_status,
        speaker_count=transcript.speaker_count,
        low_confidence_threshold=get_settings().low_confidence_threshold,
        speakers=[transcript_api.TranscriptSpeakerResponse.model_validate(speaker) for speaker in transcript.speakers],
        segments=[segment for segment in segments if _overlaps(segment, start, end)],
        sentences=[sentence for sentence in sentences if _overlaps(sentence, start, end)],
    )


def request_transcription(
    db: Session, dispatcher: JobDispatcher, project_id: str, actor: Optional[User] = None
) -> Job:
    project = get_project(db, project_id)
    ready = select(MediaAsset).where(MediaAsset.project_id == project.id, MediaAsset.status == MediaAssetStatus.READY)
    asset = db.scalars(ready.order_by(MediaAsset.created_at.desc())).first()
    if asset is None:
        raise MediaNotReadyError(ERROR_MEDIA_NOT_READY.format(project_id=project_id))
    if db.scalar(select(Transcript.id).where(Transcript.media_asset_id == asset.id)) is not None:
        raise TranscriptAlreadyExistsError(ERROR_TRANSCRIPT_ALREADY_EXISTS.format(project_id=project_id))
    return submit_transcription(db, dispatcher, asset, actor=actor)


# Correct the text of one transcript word; its position, times and speaker stay, because clips point to them.
# Source: T4.9 (MS4); FR11 (clip source intervals), FR18 (audit trail).
def correct_word(
    db: Session,
    project_id: str,
    position: int,
    correction: transcript_api.TranscriptWordCorrection,
    actor: Optional[User] = None,
) -> transcript_api.TranscriptWordResponse:
    """The stored transcript file stays as the AI wrote it; the same text again records nothing."""
    project = get_project(db, project_id)
    transcript = _latest_transcript(db, project)
    query = (
        select(TranscriptWord)
        .where(TranscriptWord.transcript_id == transcript.id, TranscriptWord.position == position)
        .with_for_update()
    )
    word = db.scalars(query).first()
    if word is None:
        raise TranscriptWordNotFoundError(ERROR_TRANSCRIPT_WORD_NOT_FOUND.format(project_id=project_id, position=position))
    if word.text != correction.text:
        record_audit(
            db,
            project.id,
            AuditAction.TRANSCRIPT_WORD_CORRECTED,
            {
                AUDIT_DETAIL_TRANSCRIPT_ID: str(transcript.id),
                AUDIT_DETAIL_WORD_POSITION: position,
                AUDIT_DETAIL_OLD_TEXT: word.text,
                AUDIT_DETAIL_NEW_TEXT: correction.text,
            },
            actor=actor,
        )
        word.text = correction.text
        word.segment.text = SENTENCE_WORD_SEPARATOR.join(other.text for other in word.segment.words)
        db.commit()
    return _word(word)


# Name one speaker of the transcript; its label stays, because words and sentences point to it.
# Source: T4.9 (MS4); docs/speaker-contract.md §11–12; FR18 (audit trail).
def rename_speaker(
    db: Session,
    project_id: str,
    label: str,
    rename: transcript_api.TranscriptSpeakerRename,
    actor: Optional[User] = None,
) -> transcript_api.TranscriptSpeakerResponse:
    """Changes only the name, never the words, the stored files or the clips; the same name again records nothing.

    Each name is unique in the transcript, ignoring case, so the interface can tell the speakers apart.
    """
    project = get_project(db, project_id)
    transcript = _latest_transcript(db, project)
    query = select(TranscriptSpeaker).where(TranscriptSpeaker.transcript_id == transcript.id).with_for_update()
    speakers = list(db.scalars(query))
    speaker = next((item for item in speakers if item.label == label), None)
    if speaker is None:
        raise TranscriptSpeakerNotFoundError(ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND.format(project_id=project_id, label=label))
    taken = next((item for item in speakers if item is not speaker and _same_name(item.name, rename.name)), None)
    if taken is not None:
        raise TranscriptSpeakerNameTakenError(ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN.format(label=taken.label, name=taken.name))
    if speaker.name != rename.name:
        record_audit(
            db,
            project.id,
            AuditAction.TRANSCRIPT_SPEAKER_RENAMED,
            {
                AUDIT_DETAIL_TRANSCRIPT_ID: str(transcript.id),
                AUDIT_DETAIL_SPEAKER_LABEL: label,
                AUDIT_DETAIL_OLD_NAME: speaker.name,
                AUDIT_DETAIL_NEW_NAME: rename.name,
            },
            actor=actor,
        )
        speaker.name = rename.name
        db.commit()
    return transcript_api.TranscriptSpeakerResponse.model_validate(speaker)


def _latest_transcript(db: Session, project: Project) -> Transcript:
    latest = select(Transcript).where(Transcript.project_id == project.id).order_by(Transcript.created_at.desc())
    transcript = db.scalars(latest).first()
    if transcript is None:
        raise TranscriptNotFoundError(ERROR_TRANSCRIPT_NOT_FOUND.format(project_id=project.id))
    return transcript


def _overlaps(
    item: Union[transcript_api.TranscriptSegmentResponse, Sentence], start: Optional[float], end: Optional[float]
) -> bool:
    """Anything that ends after start and begins before end, the same rule the range always used for segments."""
    return (start is None or item.end > start) and (end is None or item.start < end)


def _same_name(name: Optional[str], other: str) -> bool:
    """Names are compared ignoring case: "ana silva" and "Ana Silva" would look like one person."""
    return name is not None and name.casefold() == other.casefold()


def _segment(segment: TranscriptSegment) -> transcript_api.TranscriptSegmentResponse:
    return transcript_api.TranscriptSegmentResponse(
        text=segment.text,
        start=segment.start_seconds,
        end=segment.end_seconds,
        confidence=segment.confidence,
        avg_logprob=segment.avg_logprob,
        no_speech_prob=segment.no_speech_prob,
        compression_ratio=segment.compression_ratio,
        temperature=segment.temperature,
        words=[_word(word) for word in segment.words],
    )


def _word(word: TranscriptWord) -> transcript_api.TranscriptWordResponse:
    return transcript_api.TranscriptWordResponse(
        position=word.position,
        text=word.text,
        start=word.start_seconds,
        end=word.end_seconds,
        confidence=word.confidence,
        aligned=word.aligned,
        speaker=word.speaker,
    )
