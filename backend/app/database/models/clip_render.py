import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import (
    DB_ON_DELETE_CASCADE,
    DB_ON_DELETE_SET_NULL,
    FK_CLIP_ID,
    FK_JOB_ID,
    FK_PROJECT_ID,
    TABLE_CLIP_RENDERS,
)
from app.database.base import Base, utc_now


class ClipRender(Base):
    """The render of a clip (FR17): its latest job, which holds the status, and the files of the last one that finished.

    `intervals` are the clip's intervals that job renders; files are only kept while the clip stays approved with
    those intervals.
    """

    __tablename__ = TABLE_CLIP_RENDERS

    clip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_CLIP_ID, ondelete=DB_ON_DELETE_CASCADE), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_PROJECT_ID, ondelete=DB_ON_DELETE_CASCADE), index=True)
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey(FK_JOB_ID, ondelete=DB_ON_DELETE_SET_NULL))
    intervals: Mapped[List[Dict[str, Any]]] = mapped_column(JSONB)
    parts: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSONB(none_as_null=True))  # RenderedPart
    files: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSONB(none_as_null=True))  # RenderedFile
    rendered_at: Mapped[Optional[datetime]]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
