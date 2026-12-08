import asyncio
import logging
import threading
from typing import Optional

from app.core.config import LOG_FORMAT, JobTypeEnum, get_settings
from app.schemas.job import JobRequestMessage
from app.services.storage.local import LocalStorage, get_storage
from app.services.storage.object_storage import ObjectStorage, get_object_storage
from app.services.workflow.render_pipeline import run_clip_render
from app.workers.job_worker import JobWorker


# Take render jobs one at a time, cut the approved clip into its video files and publish the events to the backend.
# Source: architecture §2–§3 (Video Rendering worker; workers publish results back); MS2 FR17.
class RenderWorker(JobWorker):
    job_type = JobTypeEnum.CLIP_RENDER

    def __init__(self, url: str, storage: LocalStorage, object_storage: ObjectStorage) -> None:
        super().__init__(url)
        self._storage = storage
        self._object_storage = object_storage

    def run_job(self, request: JobRequestMessage, cancelled: Optional[threading.Event] = None) -> None:
        run_clip_render(self._storage, self._object_storage, request, self._emit, cancelled)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format=LOG_FORMAT)
    asyncio.run(RenderWorker(settings.rabbitmq_url, get_storage(), get_object_storage()).run())


if __name__ == "__main__":
    main()
