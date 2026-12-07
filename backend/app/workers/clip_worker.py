import asyncio
import logging
import threading
from typing import Optional

from app.core.config import LOG_FORMAT, JobTypeEnum, get_settings
from app.schemas.job import JobRequestMessage
from app.services.llm.factory import get_llm_provider
from app.services.llm.provider import LLMProvider
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import ObjectStorage, get_object_storage
from app.services.workflow.clip_proposal_pipeline import run_clip_proposal
from app.workers.job_worker import JobWorker


class ClipWorker(JobWorker):
    job_type = JobTypeEnum.CLIP_PROPOSAL

    def __init__(self, url: str, storage: LocalStorage, object_storage: ObjectStorage, provider: LLMProvider) -> None:
        super().__init__(url)
        self._storage = storage
        self._object_storage = object_storage
        self._provider = provider

    def run_job(self, request: JobRequestMessage, cancelled: Optional[threading.Event] = None) -> None:
        """Clip proposal cannot be stopped yet: a cancelled job runs to its end and the backend rejects its events."""
        run_clip_proposal(self._storage, self._object_storage, self._provider, request, self._emit)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format=LOG_FORMAT)
    provider = get_llm_provider()
    asyncio.run(ClipWorker(settings.rabbitmq_url, get_storage(), get_object_storage(), provider).run())


if __name__ == "__main__":
    main()
