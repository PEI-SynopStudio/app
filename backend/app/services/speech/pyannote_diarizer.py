from pathlib import Path
from typing import Any, List, Optional

import torch
from pyannote.audio import Pipeline

from app.core.config import ERROR_DIARIZATION_FAILED, ERROR_DIARIZATION_MODEL_UNAVAILABLE, PROGRESS_MAX
from app.schemas.transcript import SpeakerTurn
from app.services.video.ingestion import ProgressCallback


class PyannoteDiarizer:

    def __init__(self, name: str, revision: str, pipeline: Pipeline) -> None:
        self.name = name
        self.revision = revision
        self._pipeline = pipeline

    def diarize(self, wav_path: Path, max_speakers: Optional[int], progress: ProgressCallback) -> List[SpeakerTurn]:
        def hook(
            step_name: str, step_artifact: Any, file: Any = None, total: Optional[int] = None, completed: Optional[int] = None
        ) -> None:
            if total:
                progress(PROGRESS_MAX * completed / total)

        try:
            output = self._pipeline(str(wav_path), max_speakers=max_speakers, hook=hook)
            return [
                SpeakerTurn(speaker=label, start=segment.start, end=segment.end)
                for segment, _, label in output.speaker_diarization.itertracks(yield_label=True)
                if segment.end > segment.start
            ]
        except Exception as exc:
            raise RuntimeError(ERROR_DIARIZATION_FAILED.format(details=exc)) from exc


def load_pyannote(path: Path, name: str, device: str) -> PyannoteDiarizer:
    try:
        pipeline = Pipeline.from_pretrained(str(path))
        if pipeline is None:
            raise ValueError(path)
        pipeline.to(torch.device(device))
    except Exception as exc:
        raise RuntimeError(ERROR_DIARIZATION_MODEL_UNAVAILABLE.format(model=name, details=exc)) from exc
    return PyannoteDiarizer(name, path.name, pipeline)
