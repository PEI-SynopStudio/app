from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.job import JobRequestMessage


class JobDispatcher(ABC):
    """What the job submission depends on; RabbitMQDispatcher is the implementation."""

    @abstractmethod
    def dispatch(self, request: JobRequestMessage) -> None:
        """Hand the job over and return at once; never runs the pipeline inline."""

    def cancel(self, job_id: UUID) -> None:
        """Tell the workers to stop a job and return at once; the job is already cancelled in the database.

        Does nothing by default: only a dispatcher whose jobs run in workers has someone to tell.
        """
