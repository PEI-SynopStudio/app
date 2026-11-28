import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import ForeignKey, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import (
    CLIPS_STATUS_INDEX,
    DB_ON_DELETE_CASCADE,
    DB_ON_DELETE_SET_NULL,
    FK_JOB_ID,
    FK_PROJECT_ID,
    FK_TOPIC_ID,
    FK_TRANSCRIPT_ID,
    LLM_PROVIDER_MAX_LENGTH,
    MODEL_NAME_MAX_LENGTH,
    TABLE_CLIPS,
    ClipStatusEnum,
)
from app.database.base import Base, enum_type, utc_now


class Clip(Base):

    __tablename__ = TABLE_CLIPS
    __table_args__ = (Index(CLIPS_STATUS_INDEX, "project_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_PROJECT_ID, ondelete=DB_ON_DELETE_CASCADE), index=True)
    transcript_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_TRANSCRIPT_ID, ondelete=DB_ON_DELETE_CASCADE))
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey(FK_JOB_ID, ondelete=DB_ON_DELETE_SET_NULL))
    topic_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey(FK_TOPIC_ID, ondelete=DB_ON_DELETE_SET_NULL))
    status: Mapped[ClipStatusEnum] = mapped_column(enum_type(ClipStatusEnum), default=ClipStatusEnum.PROPOSED)
    position: Mapped[int]
    title: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    intervals: Mapped[List[Dict[str, Any]]] = mapped_column(JSONB)
    duration_seconds: Mapped[float]
    warnings: Mapped[List[str]] = mapped_column(JSONB)
    score: Mapped[Optional[float]]
    score_breakdown: Mapped[Optional[Dict[str, int]]] = mapped_column(JSONB(none_as_null=True))
    options: Mapped[Dict[str, Any]] = mapped_column(JSONB)
    ai_generated: Mapped[bool] = mapped_column(default=True)
    llm_provider: Mapped[str] = mapped_column(String(LLM_PROVIDER_MAX_LENGTH))
    llm_model: Mapped[str] = mapped_column(String(MODEL_NAME_MAX_LENGTH))
    prompt_versions: Mapped[Dict[str, str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    reviewed_at: Mapped[Optional[datetime]]

    project: Mapped["Project"] = relationship(back_populates="clips")
