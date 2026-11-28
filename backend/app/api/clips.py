from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_project_access
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import CLIPS_ROUTE, CLIPS_ROUTE_TAG, PROJECTS_ROUTE_PREFIX
from app.database.models import User
from app.database.session import get_db
from app.schemas.clips import ClipOptions
from app.schemas.job import JobStatusResponseSchema
from app.services.clips.clips import request_clip_proposal
from app.services.storage.object_storage import ObjectStorage, get_object_storage
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.rabbitmq import get_dispatcher

router = APIRouter(
    prefix=PROJECTS_ROUTE_PREFIX, tags=[CLIPS_ROUTE_TAG], dependencies=[Depends(require_project_access)]
)


@router.post(CLIPS_ROUTE, status_code=status.HTTP_202_ACCEPTED, response_model=JobStatusResponseSchema)
def request_clips(
    project_id: str,
    body: ClipOptions,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    object_storage: ObjectStorage = Depends(get_object_storage),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
):
    try:
        return request_clip_proposal(db, object_storage, dispatcher, project_id, body, actor=user)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc
