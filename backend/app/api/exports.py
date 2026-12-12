from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.dependencies import require_project_access
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import (
    CLIP_EXPORT_ROUTE,
    CLIP_SUBTITLES_HEADERS,
    CLIP_SUBTITLES_ROUTE,
    EXPORT_SUBTITLES_CONTENT_TYPE,
    EXPORTS_ROUTE_TAG,
    PROJECTS_ROUTE_PREFIX,
)
from app.database.session import get_db
from app.schemas.export_api import ClipExportResponse
from app.services.clips.exports import read_clip_export, read_clip_subtitles
from app.services.storage.object_storage import ObjectStorage, get_object_storage

router = APIRouter(
    prefix=PROJECTS_ROUTE_PREFIX, tags=[EXPORTS_ROUTE_TAG], dependencies=[Depends(require_project_access)]
)


# The export of an approved clip: signed, temporary links to its 16:9 and 9:16 MP4, its WebVTT and its metadata.json.
# Source: MS2 FR15, FR16, FR19; MS3 §1.1.6 (signed, time-limited links), §1.3.4 (WebVTT); T4.24.
@router.get(CLIP_EXPORT_ROUTE, response_model=ClipExportResponse)
def read_export(
    project_id: str,
    clip_id: str,
    db: Session = Depends(get_db),
    object_storage: ObjectStorage = Depends(get_object_storage),
):
    try:
        return read_clip_export(db, object_storage, project_id, clip_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


# The WebVTT of an approved, rendered clip, read by the app's player on files without burned-in subtitles.
# Source: MS2 FR15, FR17; MS3 §1.3.4 (WebVTT); T4.22.
@router.get(
    CLIP_SUBTITLES_ROUTE,
    response_class=Response,
    responses={200: {"content": {EXPORT_SUBTITLES_CONTENT_TYPE: {}}}},
)
def read_subtitles(project_id: str, clip_id: str, db: Session = Depends(get_db)):
    try:
        text = read_clip_subtitles(db, project_id, clip_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc
    return Response(text, media_type=EXPORT_SUBTITLES_CONTENT_TYPE, headers=CLIP_SUBTITLES_HEADERS)