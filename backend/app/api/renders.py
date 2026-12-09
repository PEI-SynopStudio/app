from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_project_access
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import CLIP_RENDER_ROUTE, PROJECTS_ROUTE_PREFIX, RENDERS_ROUTE_TAG
from app.database.models import User
from app.database.session import get_db
from app.schemas.job import JobStatusResponseSchema
from app.schemas.render_api import ClipRenderResponse
from app.services.clips.renders import read_clip_render, request_clip_render
from app.services.storage.object_storage import ObjectStorage, get_object_storage
from app.services.workflow.dispatcher import JobDispatcher
from app.services.workflow.rabbitmq import get_dispatcher

router = APIRouter(
    prefix=PROJECTS_ROUTE_PREFIX, tags=[RENDERS_ROUTE_TAG], dependencies=[Depends(require_project_access)]
)


# Render an approved clip into its 16:9 and 9:16 MP4 files; answers at once, the worker does the rest.
# Source: MS2 FR15 (only approved clips are rendered), FR17; T4.20 (the API refuses clips that are not approved).
@router.post(CLIP_RENDER_ROUTE, status_code=status.HTTP_202_ACCEPTED, response_model=JobStatusResponseSchema)
def render_clip(
    project_id: str,
    clip_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    object_storage: ObjectStorage = Depends(get_object_storage),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
):
    try:
        return request_clip_render(db, object_storage, dispatcher, project_id, clip_id, actor=user)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


# The render of a clip: its latest job and the files of the last render that finished, with signed links.
# Source: MS2 FR17, FR19 (the export page builds on it); MS3 §1.1.6 (signed, time-limited media links).
@router.get(CLIP_RENDER_ROUTE, response_model=ClipRenderResponse)
def read_render(
    project_id: str,
    clip_id: str,
    db: Session = Depends(get_db),
    object_storage: ObjectStorage = Depends(get_object_storage),
):
    try:
        return read_clip_render(db, object_storage, project_id, clip_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc
