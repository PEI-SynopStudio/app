import uuid
from typing import Any, Dict, Optional

from sqlalchemy import delete, func
from sqlalchemy.orm import Session

from app.core.config import AUDIT_RETENTION_MONTHS, AuditAction
from app.database.models import AuditLog, User
from app.services.auth.auth import actor_hash


# Add one entry to the audit log; the caller commits it together with the change it records.
# Source: MS2 FR18 (audit trail); MS3 §1.4.3 (licence and editorial records kept for 12 months);
# MS3 §1.1.3 (the user is recorded as a SHA-256 of their ID, never by email).
def record_audit(
    db: Session,
    project_id: uuid.UUID,
    action: AuditAction,
    details: Optional[Dict[str, Any]] = None,
    actor: Optional[User] = None,
) -> AuditLog:
    """Without an actor the entry was made by the system (worker results, the periodic sweep)."""
    entry = AuditLog(
        project_id=project_id,
        action=action,
        details=details or {},
        actor_hash=actor_hash(actor.id) if actor else None,
    )
    db.add(entry)
    return entry


# Delete the audit entries past their retention period; called by the periodic sweep.
# Source: MS3 §1.4.3 (licence and editorial records kept for 12 months); T4.25.
def purge_expired_audit_entries(db: Session) -> int:
    """Returns how many were deleted.

    PostgreSQL computes the limit, as the trigger of migration 0002 does, so the trigger never refuses a row.
    A bulk DELETE does not go through the ORM listener that refuses deleting a single entry.
    """
    cutoff = func.now() - func.make_interval(0, AUDIT_RETENTION_MONTHS)
    result = db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
    db.commit()
    return result.rowcount
