import asyncio
import logging
import threading
from typing import Optional

from app.core.config import LOG_DIARIZATION_MODEL_UNAVAILABLE, LOG_FORMAT, JobTypeEnum, get_settings
from app.schemas.job import JobRequestMessage
from app.services.speech.models import load_aligner, load_diarizer, load_whisper
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import ObjectStorage, get_object_storage
from app.services.workflow.transcription_pipeline import SpeechModels, run_transcription
from app.workers.job_worker import JobWorker

logger = logging.getLogger(__name__)


class SpeechWorker(JobWorker):
    job_type = JobTypeEnum.TRANSCRIPTION

    def __init__(self, url: str, storage: LocalStorage, object_storage: ObjectStorage, models: SpeechModels) -> None:
        super().__init__(url)
        self._storage = storage
        self._object_storage = object_storage
        self._models = models

    def run_job(self, request: JobRequestMessage, cancelled: Optional[threading.Event] = None) -> None:
        """Transcription cannot be stopped yet: a cancelled job runs to its end and the backend rejects its events."""
        run_transcription(self._storage, self._object_storage, self._models, request, self._emit)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    settings = get_settings()
    whisper = load_whisper()
    load_aligner(settings.default_language)
    if settings.diarization_enabled:
        try:
            load_diarizer()
        except RuntimeError:
            logger.exception(LOG_DIARIZATION_MODEL_UNAVAILABLE)
    models = SpeechModels(whisper, load_aligner, load_diarizer if settings.diarization_enabled else None)
    asyncio.run(SpeechWorker(settings.rabbitmq_url, get_storage(), get_object_storage(), models).run())


if __name__ == "__main__":
    main()
