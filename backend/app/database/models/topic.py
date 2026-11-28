import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import (
    DB_ON_DELETE_CASCADE,
    DB_ON_DELETE_SET_NULL,
    FK_JOB_ID,
    FK_PROJECT_ID,
    FK_TRANSCRIPT_ID,
    LLM_PROVIDER_MAX_LENGTH,
    MODEL_NAME_MAX_LENGTH,
    PROMPT_VERSION_MAX_LENGTH,
    TABLE_TOPICS,
)
from app.database.base import Base, utc_now


class Topic(Base):

    __tablename__ = TABLE_TOPICS
    __table_args__ = (UniqueConstraint("transcript_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_PROJECT_ID, ondelete=DB_ON_DELETE_CASCADE), index=True)
    transcript_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(FK_TRANSCRIPT_ID, ondelete=DB_ON_DELETE_CASCADE))
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey(FK_JOB_ID, ondelete=DB_ON_DELETE_SET_NULL))
    position: Mapped[int]
    first_sentence: Mapped[int]
    last_sentence: Mapped[int]
    first_word: Mapped[int]
    last_word: Mapped[int]
    start_seconds: Mapped[float]
    end_seconds: Mapped[float]
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    ai_generated: Mapped[bool] = mapped_column(default=True)
    llm_provider: Mapped[str] = mapped_column(String(LLM_PROVIDER_MAX_LENGTH))
    llm_model: Mapped[str] = mapped_column(String(MODEL_NAME_MAX_LENGTH))
    prompt_version: Mapped[str] = mapped_column(String(PROMPT_VERSION_MAX_LENGTH))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
