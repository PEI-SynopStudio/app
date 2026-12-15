from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import require_project_access
from app.core.config import (
    AUDIT_LIST_DEFAULT_LIMIT,
    AUDIT_LIST_MAX_LIMIT,
    AUDIT_LIST_MIN_LIMIT,
    AUDIT_LIST_MIN_OFFSET,
    AUDIT_ROUTE,
    AUDIT_ROUTE_TAG,
    PROJECTS_ROUTE_PREFIX,
)
from app.database.models import Project
from app.database.session import get_db
from app.schemas.audit import AuditPage
from app.services.audit.audit import list_audit_entries

router = APIRouter(prefix=PROJECTS_ROUTE_PREFIX, tags=[AUDIT_ROUTE_TAG])


# Return a project's history: what was done, by the user, the AI or the system, and when; only for its owner.
# Source: T4.25; MS2 FR18 (UC19, UC22; US30, US31); MS3 §1.1.6 (someone else's project answers 404).
@router.get(AUDIT_ROUTE, response_model=AuditPage)
def read_audit(
    limit: int = Query(default=AUDIT_LIST_DEFAULT_LIMIT, ge=AUDIT_LIST_MIN_LIMIT, le=AUDIT_LIST_MAX_LIMIT),
    offset: int = Query(default=AUDIT_LIST_MIN_OFFSET, ge=AUDIT_LIST_MIN_OFFSET),
    project: Project = Depends(require_project_access),
    db: Session = Depends(get_db),
):
    return list_audit_entries(db, project.id, limit=limit, offset=offset)
