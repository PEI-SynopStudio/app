from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import ERROR_CLIPS_TRANSCRIPT_NOT_READY
from app.database.models import Job, User
from app.schemas.clips import ClipOptions
from app.services.projects.projects import require_ingestion_allowed
from app.services.storage.object_storage import ObjectStorage
from app.services.transcripts.transcripts import TranscriptNotFoundError, read_transcript
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.submission import submit_clip_proposal


class ClipsTranscriptNotReadyError(Exception):
    pass


def request_clip_proposal(
    db: Session,
    object_storage: ObjectStorage,
    dispatcher: JobDispatcher,
    project_id: str,
    options: ClipOptions,
    actor: Optional[User] = None,
) -> Job:
    require_ingestion_allowed(db, project_id)
    try:
        transcript = read_transcript(db, project_id)
    except TranscriptNotFoundError as exc:
        raise ClipsTranscriptNotReadyError(ERROR_CLIPS_TRANSCRIPT_NOT_READY.format(project_id=project_id)) from exc
    return submit_clip_proposal(db, object_storage, dispatcher, project_id, transcript, options, actor=actor)
