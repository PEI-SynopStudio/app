from pathlib import Path
from typing import List, Optional, Protocol

from app.schemas.transcript import SpeakerTurn
from app.services.video.ingestion import ProgressCallback


class Diarizer(Protocol):
    name: str
    revision: str

    def diarize(self, wav_path: Path, max_speakers: Optional[int], progress: ProgressCallback) -> List[SpeakerTurn]:
        ...
