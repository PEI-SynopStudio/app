import asyncio
import logging
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Deque, Optional, Tuple
from uuid import UUID

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractIncomingMessage
from aio_pika.exceptions import CONNECTION_EXCEPTIONS
from pydantic import ValidationError

from app.core.config import (
    BROKER_CONTENT_TYPE,
    BROKER_PUBLISH_TIMEOUT_SECONDS,
    JOB_EVENTS_ROUTING_KEY,
    LOG_WORKER_BROKER_UNAVAILABLE,
    LOG_WORKER_INVALID_MESSAGE,
    LOG_WORKER_JOB_CANCELLED,
    LOG_WORKER_JOB_CRASHED,
    WORKER_CANCELLED_JOBS_MEMORY,
    WORKER_EVENT_RETRY_INTERVAL_SECONDS,
    WORKER_EVENT_RETRY_SECONDS,
    WORKER_POLL_INTERVAL_SECONDS,
    JobTypeEnum,
)
from app.schemas.job import JobCancelMessage, JobRequestMessage, JobUpdateEventSchema
from app.services.workflow.rabbitmq import declare_cancellation_exchange, declare_event_queue, declare_job_queue

logger = logging.getLogger(__name__)


# Take jobs of one type one at a time, run them in a thread, publish their events to the backend
# and stop the running job when the API cancels it.
# Source: architecture §2 (workers publish results back); T4.5 (cancel the running ingestion).
class JobWorker(ABC):
    """Never touches PostgreSQL: everything the backend needs travels in the events."""

    job_type: JobTypeEnum

    def __init__(self, url: str) -> None:
        self._url = url
        # Used only on the event loop, where both the cancellation consumer and process_next run: no lock needed.
        self._cancelled_jobs: Deque[UUID] = deque(maxlen=WORKER_CANCELLED_JOBS_MEMORY)
        self._running: Optional[Tuple[UUID, threading.Event]] = None

    @abstractmethod
    def run_job(self, request: JobRequestMessage, cancelled: Optional[threading.Event] = None) -> None:
        """Blocking: runs in a thread and reports every step through self._emit.

        `cancelled` is set when the API cancels the job; a pipeline that supports it stops at its next check.
        """

    async def run(self) -> None:
        connection = await aio_pika.connect_robust(self._url)
        async with connection:
            await self.open(await connection.channel())
            while True:
                try:
                    found = await self.process_next()
                except CONNECTION_EXCEPTIONS as exc:
                    # The robust connection comes back by itself; a job not yet acknowledged stays in the queue.
                    logger.warning(LOG_WORKER_BROKER_UNAVAILABLE, exc)
                    found = False
                if not found:
                    await asyncio.sleep(WORKER_POLL_INTERVAL_SECONDS)

    async def open(self, channel: AbstractChannel) -> None:
        self._loop = asyncio.get_running_loop()
        self._events, _ = await declare_event_queue(channel)
        _, self._queue = await declare_job_queue(channel, self.job_type.value)
        # A queue of this worker only, removed with its connection: every worker hears every cancellation.
        cancellations = await channel.declare_queue(exclusive=True)
        await cancellations.bind(await declare_cancellation_exchange(channel))
        await cancellations.consume(self._on_cancel, no_ack=True)

    async def process_next(self) -> bool:
        """Run the next job, if any; returns False when the queue is empty.

        Jobs are fetched one by one instead of consumed as a stream: a second message delivered while a
        4 h job runs would stay unacknowledged and hit the broker's consumer timeout (30 min).
        """
        message = await self._queue.get(fail=False)
        if message is None:
            return False

        try:
            request = JobRequestMessage.model_validate_json(message.body)
        except ValidationError:
            logger.error(LOG_WORKER_INVALID_MESSAGE, message.message_id)
            await message.reject(requeue=False)
            return True

        # No automatic retries: a worker that dies leaves the job processing until the sweep marks it as timeout.
        await message.ack()
        cancelled = threading.Event()
        if request.job_id in self._cancelled_jobs:
            # Cancelled while it waited in the queue: the pipeline only cleans up what the job left behind.
            cancelled.set()
        self._running = (request.job_id, cancelled)
        try:
            await asyncio.to_thread(self.run_job, request, cancelled)
        except Exception:
            # The pipeline has already reported the failure; the worker stays up for the next job.
            logger.exception(LOG_WORKER_JOB_CRASHED, request.job_id)
        finally:
            self._running = None
        return True

    async def _on_cancel(self, message: AbstractIncomingMessage) -> None:
        """Remember the cancellation and stop the job if it is the one running now."""
        try:
            job_id = JobCancelMessage.model_validate_json(message.body).job_id
        except ValidationError:
            logger.error(LOG_WORKER_INVALID_MESSAGE, message.message_id)
            return
        self._cancelled_jobs.append(job_id)
        if self._running is not None and self._running[0] == job_id:
            logger.info(LOG_WORKER_JOB_CANCELLED, job_id)
            self._running[1].set()

    def _emit(self, event: JobUpdateEventSchema) -> None:
        """Called from the pipeline thread; returns once the broker has confirmed the event.

        Retried for a while, so a short broker outage does not lose hours of work. A repeated event is harmless:
        the backend ignores events that change nothing.
        """
        deadline = time.monotonic() + WORKER_EVENT_RETRY_SECONDS
        while True:
            future = asyncio.run_coroutine_threadsafe(self._publish_event(event), self._loop)
            try:
                future.result(BROKER_PUBLISH_TIMEOUT_SECONDS)
                return
            except CONNECTION_EXCEPTIONS as exc:  # a timeout is an OSError too
                if time.monotonic() >= deadline:
                    raise
                logger.warning(LOG_WORKER_BROKER_UNAVAILABLE, exc)
                time.sleep(WORKER_EVENT_RETRY_INTERVAL_SECONDS)

    async def _publish_event(self, event: JobUpdateEventSchema) -> None:
        message = aio_pika.Message(
            body=event.model_dump_json().encode(),
            content_type=BROKER_CONTENT_TYPE,
            message_id=str(event.event_id),
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._events.publish(message, JOB_EVENTS_ROUTING_KEY)
