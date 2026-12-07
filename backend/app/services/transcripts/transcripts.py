from typing import Optional, Union

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import (
    ERROR_MEDIA_NOT_READY,
    ERROR_TRANSCRIPT_ALREADY_EXISTS,
    ERROR_TRANSCRIPT_NOT_FOUND,
    ERROR_TRANSCRIPT_RANGE,
    MediaAssetStatus,
)
from app.database.models import Job, MediaAsset, Project, Transcript, TranscriptSegment, TranscriptWord, User
from app.schemas import transcript as schema
from app.schemas import transcript_api
from app.schemas.clips import Sentence
from app.services.clips.sentences import build_sentences
from app.services.projects.projects import get_project
from app.services.video.playback import MediaNotReadyError
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.submission import submit_transcription


class TranscriptNotFoundError(LookupError):
    pass


class TranscriptAlreadyExistsError(Exception):
    pass


def read_transcript(
    db: Session, project_id: str, start: Optional[float] = None, end: Optional[float] = None
) -> transcript_api.TranscriptResponse:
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
    )
