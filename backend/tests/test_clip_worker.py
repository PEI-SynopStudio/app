import importlib
import sys
import types
import uuid

from app.core.config import JobTypeEnum
from app.schemas.clips import ClipOptions
from app.schemas.job import ClipProposalParams, JobRequestMessage
from app.services.storage.local import LocalStorage
from fake_llm_provider import FakeLLMProvider
from in_memory_object_storage import InMemoryObjectStorage

PIPELINE_MODULE = "app.services.workflow.clip_proposal_pipeline"
WORKER_MODULE = "app.workers.clip_worker"


def load_worker(monkeypatch, calls):
    pipeline = types.ModuleType(PIPELINE_MODULE)
    pipeline.run_clip_proposal = lambda *arguments: calls.append(arguments)
    monkeypatch.setitem(sys.modules, PIPELINE_MODULE, pipeline)
    monkeypatch.delitem(sys.modules, WORKER_MODULE, raising=False)
    return importlib.import_module(WORKER_MODULE)


def test_the_worker_hands_each_clip_job_to_the_pipeline(monkeypatch, tmp_path):
    calls = []
    clip_worker = load_worker(monkeypatch, calls)
    storage, object_storage, provider = LocalStorage(tmp_path / "media"), InMemoryObjectStorage(), FakeLLMProvider({})
    worker = clip_worker.ClipWorker("amqp://unused", storage, object_storage, provider)
    request = JobRequestMessage(
        job_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        parameters=ClipProposalParams(transcript_id=uuid.uuid4(), options=ClipOptions()),
        transcript_key="clips/job/transcript.json",
    )

    worker.run_job(request)

    assert worker.job_type is JobTypeEnum.CLIP_PROPOSAL
    assert calls == [(storage, object_storage, provider, request, worker._emit)]
