from typing import List, Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_project_access
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import CLIP_ROUTE, CLIPS_ROUTE, CLIPS_ROUTE_TAG, PROJECTS_ROUTE_PREFIX, TOPICS_ROUTE, ClipStatusEnum
from app.database.models import User
from app.database.session import get_db
from app.schemas.clip_api import ClipListResponse, ClipResponse, ClipStatusUpdate, TopicResponse
from app.schemas.clips import ClipOptions
from app.schemas.job import JobStatusResponseSchema
from app.services.clips.clips import get_clip, list_clips, list_topics, request_clip_proposal, review_clip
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


@router.get(CLIPS_ROUTE, response_model=ClipListResponse)
def read_clips(project_id: str, status: Optional[ClipStatusEnum] = None, db: Session = Depends(get_db)):
    try:
        return list_clips(db, project_id, status)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


@router.get(CLIP_ROUTE, response_model=ClipResponse)
def read_clip(project_id: str, clip_id: str, db: Session = Depends(get_db)):
    try:
        return get_clip(db, project_id, clip_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


@router.patch(CLIP_ROUTE, response_model=ClipResponse)
def review(
    project_id: str,
    clip_id: str,
    body: ClipStatusUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    object_storage: ObjectStorage = Depends(get_object_storage),
):
    try:
        return review_clip(db, object_storage, project_id, clip_id, body, actor=user)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


@router.get(TOPICS_ROUTE, response_model=List[TopicResponse])
def read_topics(project_id: str, db: Session = Depends(get_db)):
    try:
        return list_topics(db, project_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc
