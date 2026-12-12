from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.core.config import AspectRatioEnum, ExportFileKindEnum
from app.schemas.transcript import Count


class ExportFileResponse(BaseModel):
    """One file of a clip's export, with a signed, temporary link that saves it instead of its storage key."""

    kind: ExportFileKindEnum
    aspect_ratio: Optional[AspectRatioEnum]  # only for videos
    name: str  # the name the browser saves it under, like clip-3-portrait.mp4
    content_type: str
    size_bytes: Count
    download_url: str


class ClipExportResponse(BaseModel):
    """Body of GET /projects/{project_id}/clips/{clip_id}/export: both MP4 files, the WebVTT and metadata.json."""

    clip_id: uuid.UUID
    number: int
    title: str
    files: List[ExportFileResponse] = Field(min_length=1)
    rendered_at: datetime
    expires_in_seconds: int  # the links stop working after this; ask again before