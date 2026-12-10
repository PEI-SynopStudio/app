import asyncio
from functools import lru_cache
from typing import Tuple
from uuid import UUID

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractExchange, AbstractQueue
from aio_pika.exceptions import AMQPError

from app.core.config import (
    BROKER_CONTENT_TYPE,
    BROKER_PUBLISH_TIMEOUT_SECONDS,
    ERROR_JOB_CANCEL_NOT_SENT,
    ERROR_JOB_DISPATCH_FAILED,
    FANOUT_ROUTING_KEY,
    JOB_CANCELLATIONS_EXCHANGE,
    JOB_EVENTS_EXCHANGE,
    JOB_EVENTS_QUEUE,
    JOB_EVENTS_ROUTING_KEY,
    JOBS_EXCHANGE,
    JOBS_QUEUE_FORMAT,
    MEDIA_EVENTS_EXCHANGE,
    MEDIA_INGESTED_EVENT,
    MEDIA_INGESTED_QUEUE,
    NOTIFICATION_EMAIL_ROUTING_KEY,
    NOTIFICATION_EMAILS_QUEUE,
    NOTIFICATIONS_EXCHANGE,
    TRANSCRIPT_READY_EVENT,
    TRANSCRIPT_READY_QUEUE,
    DEAD_LETTER_EXCHANGE,
    DEAD_LETTER_EXCHANGE_ARG,
    DEAD_LETTER_QUEUE,
    DEAD_LETTER_MAX_LENGTH,
    DEAD_LETTER_TTL_MS,
    QUEUE_MAX_LENGTH_ARG,
    QUEUE_MESSAGE_TTL_ARG,
    get_settings,
)
from app.core.exceptions import JobDispatchError
from app.schemas.job import JobCancelMessage, JobRequestMessage
from app.services.workflow.dispatcher import JobDispatcher

async def declare_dead_letter_queue(channel: AbstractChannel) -> Tuple[AbstractExchange, AbstractQueue]:
    """Keep rejected job requests and worker events for inspection instead of dropping them"""
    exchange = await channel.declare_exchange(DEAD_LETTER_EXCHANGE, aio_pika.ExchangeType.FANOUT, durable=True)
    queue = await channel.declare_queue(DEAD_LETTER_QUEUE, durable=True, arguments={QUEUE_MAX_LENGTH_ARG: DEAD_LETTER_MAX_LENGTH, QUEUE_MESSAGE_TTL_ARG: DEAD_LETTER_TTL_MS})
    await queue.bind(exchange)
    return exchange, queue


async def declare_job_queue(channel: AbstractChannel, job_type: str) -> Tuple[AbstractExchange, AbstractQueue]:
    """Declared by both sides, so a job published before its worker starts waits in the queue."""
    await declare_dead_letter_queue(channel)
    exchange = await channel.declare_exchange(JOBS_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    queue = await channel.declare_queue(JOBS_QUEUE_FORMAT.format(job_type=job_type), durable=True, arguments={DEAD_LETTER_EXCHANGE_ARG: DEAD_LETTER_EXCHANGE})
    await queue.bind(exchange, job_type)
    return exchange, queue


async def declare_event_queue(channel: AbstractChannel) -> Tuple[AbstractExchange, AbstractQueue]:
    """Worker to backend; the queue keeps the events while the backend is not reading them."""
    await declare_dead_letter_queue(channel)
    exchange = await channel.declare_exchange(JOB_EVENTS_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    queue = await channel.declare_queue(JOB_EVENTS_QUEUE, durable=True, arguments={DEAD_LETTER_EXCHANGE_ARG: DEAD_LETTER_EXCHANGE})
    await queue.bind(exchange, JOB_EVENTS_ROUTING_KEY)
    return exchange, queue


async def declare_cancellation_exchange(channel: AbstractChannel) -> AbstractExchange:
    """No queue of its own: each worker binds a temporary one while it runs.

    A cancellation sent while no worker listens is lost, which is harmless: the job is cancelled in the database
    and the backend rejects the events of a cancelled job.
    """
    return await channel.declare_exchange(JOB_CANCELLATIONS_EXCHANGE, aio_pika.ExchangeType.FANOUT, durable=True)


async def declare_media_events_exchange(channel: AbstractChannel) -> AbstractExchange:
    exchange = await channel.declare_exchange(MEDIA_EVENTS_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    for queue_name, routing_key in ((MEDIA_INGESTED_QUEUE, MEDIA_INGESTED_EVENT), (TRANSCRIPT_READY_QUEUE, TRANSCRIPT_READY_EVENT)):
        queue = await channel.declare_queue(queue_name, durable=True)
        await queue.bind(exchange, routing_key)
    return exchange


async def declare_media_ingested_queue(channel: AbstractChannel) -> AbstractQueue:
    await declare_media_events_exchange(channel)
    return await channel.declare_queue(MEDIA_INGESTED_QUEUE, durable=True)


async def declare_notification_emails_queue(channel: AbstractChannel) -> Tuple[AbstractExchange, AbstractQueue]:
    """Backend to its email sender; declared by both sides, so an email published before the sender starts waits."""
    await declare_dead_letter_queue(channel)
    exchange = await channel.declare_exchange(NOTIFICATIONS_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    queue = await channel.declare_queue(
        NOTIFICATION_EMAILS_QUEUE, durable=True, arguments={DEAD_LETTER_EXCHANGE_ARG: DEAD_LETTER_EXCHANGE}
    )
    await queue.bind(exchange, NOTIFICATION_EMAIL_ROUTING_KEY)
    return exchange, queue


# Publish each job to the durable jobs exchange, with its type as the routing key.
# Source: architecture §2 (job queue between backend and workers); MS2 FR02 – Outputs (asynchronous ingestion).
class RabbitMQDispatcher(JobDispatcher):
    """Opens one short connection per job: submissions are rare and the API endpoints are synchronous."""

    def __init__(self, url: str) -> None:
        self._url = url

    def dispatch(self, request: JobRequestMessage) -> None:
        """Returns once the broker has confirmed the message; raises JobDispatchError otherwise."""
        try:
            asyncio.run(asyncio.wait_for(self._publish(request), BROKER_PUBLISH_TIMEOUT_SECONDS))
        except (AMQPError, OSError) as exc:  # a timeout is an OSError too
            raise JobDispatchError(ERROR_JOB_DISPATCH_FAILED) from exc

    async def _publish(self, request: JobRequestMessage) -> None:
        job_type = request.parameters.job_type
        connection = await aio_pika.connect(self._url)
        async with connection:
            exchange, _ = await declare_job_queue(await connection.channel(), job_type)
            message = aio_pika.Message(
                body=request.model_dump_json().encode(),
                content_type=BROKER_CONTENT_TYPE,
                message_id=str(request.job_id),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            await exchange.publish(message, job_type)

    # Tell every worker that a job was cancelled, so the one running it stops.
    # Source: T4.5 (button to cancel the running ingestion); architecture §2 (workers never touch PostgreSQL).
    def cancel(self, job_id: UUID) -> None:
        """Returns once the broker has confirmed the message; raises JobDispatchError otherwise."""
        try:
            asyncio.run(asyncio.wait_for(self._publish_cancel(job_id), BROKER_PUBLISH_TIMEOUT_SECONDS))
        except (AMQPError, OSError) as exc:  # a timeout is an OSError too
            raise JobDispatchError(ERROR_JOB_CANCEL_NOT_SENT) from exc

    async def _publish_cancel(self, job_id: UUID) -> None:
        """Not persistent: the workers' queues are temporary, so there is nothing to keep across a broker restart."""
        connection = await aio_pika.connect(self._url)
        async with connection:
            exchange = await declare_cancellation_exchange(await connection.channel())
            message = aio_pika.Message(
                body=JobCancelMessage(job_id=job_id).model_dump_json().encode(),
                content_type=BROKER_CONTENT_TYPE,
                message_id=str(job_id),
            )
            await exchange.publish(message, FANOUT_ROUTING_KEY)


@lru_cache
def get_dispatcher() -> JobDispatcher:
    """One dispatcher per process (FastAPI dependency)."""
    return RabbitMQDispatcher(get_settings().rabbitmq_url)

