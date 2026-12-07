from __future__ import annotations

from app.schemas.transcript import TranscriptMetadata, TranscriptSegment


class TranscriptResponse(TranscriptMetadata):

    segments: list[TranscriptSegment]
