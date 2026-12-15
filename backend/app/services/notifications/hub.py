import asyncio
import uuid
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from typing import Dict, Sequence, Set

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import NOTIFICATION_QUEUE_SIZE, NotificationEventType
from app.schemas.notification import NotificationEvent
from app.services.notifications.notifications import job_notifications


# Hand each new notification to the open sockets of its user, on every device.
# Source: T4.39 (new notifications appear without reloading the page; each user sees only their own).
class NotificationHub:
    """Used only from the API's event loop. Unlike the progress hub, nothing is skipped: every notification counts."""

    def __init__(self) -> None:
        self._watchers: Dict[uuid.UUID, Set[asyncio.Queue]] = defaultdict(set)

    @contextmanager
    def watch(self, user_id: uuid.UUID) -> Generator[asyncio.Queue, None, None]:
        events: asyncio.Queue = asyncio.Queue(maxsize=NOTIFICATION_QUEUE_SIZE)
        self._watchers[user_id].add(events)
        try:
            yield events
        finally:
            self._watchers[user_id].discard(events)
            if not self._watchers[user_id]:
                del self._watchers[user_id]

    def publish(self, user_id: uuid.UUID, event: NotificationEvent) -> None:
        for events in self._watchers.get(user_id, ()):
            if events.full():
                events.get_nowait()
            events.put_nowait(event)


async def notify_watchers(
    hub: NotificationHub, session_factory: sessionmaker[Session], job_ids: Sequence[uuid.UUID]
) -> None:
    """Publish the notifications of jobs that just ended; read after the commit that created them."""
    if not job_ids:
        return
    for user_id, notification in await asyncio.to_thread(_read, session_factory, job_ids):
        hub.publish(user_id, NotificationEvent(type=NotificationEventType.CREATED, notification=notification))


def _read(session_factory: sessionmaker[Session], job_ids: Sequence[uuid.UUID]):
    with session_factory() as db:
        return job_notifications(db, job_ids)


@lru_cache
def get_notification_hub() -> NotificationHub:
    """One hub per API process, shared by the event consumer, the sweep and the WebSocket endpoint."""
    return NotificationHub()
