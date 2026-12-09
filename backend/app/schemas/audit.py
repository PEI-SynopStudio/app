import uuid
from datetime import datetime
from typing import Any, Dict, List

from pydantic import BaseModel

from app.core.config import AuditAction, AuditActorEnum


class AuditEntryResponse(BaseModel):
    """One entry of a project's history: what was done, by whom and when; the user's hash is never shown."""

    id: uuid.UUID
    action: AuditAction
    actor: AuditActorEnum
    details: Dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    items: List[AuditEntryResponse]
    # Number of entries of the project, for the pagination.
    total: int
    limit: int
    offset: int
