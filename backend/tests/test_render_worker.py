import threading
import uuid

from app.core.config import JobTypeEnum
from app.schemas.clips import SourceInterval
from app.schemas.job import ClipRenderParams, JobRequestMessage
from app.schemas.render import RenderPart
from app.services.storage.local import LocalStorage
from app.workers import render_worker
from app.workers.render_worker import RenderWorker
from in_memory_object_storage import InMemoryObjectStorage


def test_the_worker_hands_each_render_job_to_the_pipeline(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(render_worker, "run_clip_render", lambda *arguments: calls.append(arguments))
    storage, object_storage = LocalStorage(tmp_path / "media"), InMemoryObjectStorage()
    worker = RenderWorker("amqp://unused", storage, object_storage)
    interval = SourceInterval(first_sentence=0, last_sentence=0, first_word=0, last_word=3, start=1.0, end=2.0)
    request = JobRequestMessage(
        job_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        parameters=ClipRenderParams(
            clip_id=uuid.uuid4(), intervals=[interval], parts=[RenderPart(start=0.9, end=2.1)]
        ),
        source_key="source/original.mp4",
    )
    cancelled = threading.Event()

    worker.run_job(request, cancelled)

    assert worker.job_type is JobTypeEnum.CLIP_RENDER
    assert calls == [(storage, object_storage, request, worker._emit, cancelled)]
