from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.core.config import AspectRatioEnum, CaptionStyle
from app.schemas.job import JobStatusResponseSchema
from app.schemas.render import RenderedPart
from app.schemas.transcript import Count, Seconds


class RenderedFileResponse(BaseModel):
    """A rendered MP4 with signed, temporary links instead of its storage key."""

    aspect_ratio: AspectRatioEnum
    width: Count
    height: Count
    frame_rate: float
    duration_seconds: Seconds
    size_bytes: Count
    subtitles_style: Optional[CaptionStyle] = None  # burned into the file; the app player then adds no WebVTT
    url: str  # signed link to play the file
    download_url: str  # signed link that saves the file


class ClipRenderResponse(BaseModel):
    """Body of GET /projects/{project_id}/clips/{clip_id}/render."""

    clip_id: uuid.UUID
    job: Optional[JobStatusResponseSchema]  # the latest render job of the clip; its progress also comes on the WebSocket
    files: List[RenderedFileResponse]  # empty until a render finishes, and after the clip stops being approved
    parts: List[RenderedPart]  # where each part of the original starts in the rendered clip
    rendered_at: Optional[datetime]
    expires_in_seconds: Optional[int]  # the links stop working after this; ask again before
