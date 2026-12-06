import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.storage import LocalStorage
from app.models.job import Job, JobStatus


class JobCancelledError(Exception):
    """Raised inside a handler when the job was cancelled (or deleted) while running."""


class JobContext:
    """What a handler gets: its payload, DB sessions, storage and a progress reporter."""

    def __init__(
        self,
        *,
        job_id: uuid.UUID,
        project_id: uuid.UUID | None,
        payload: dict[str, Any],
        session_factory: sessionmaker[Session],
        settings: Settings,
    ) -> None:
        self.job_id = job_id
        self.project_id = project_id
        self.payload = payload
        self.settings = settings
        self.storage = LocalStorage(settings.storage_dir)
        self._session_factory = session_factory

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._session_factory() as s:
            yield s

    def progress(self, percent: int, message: str = "") -> None:
        """Report progress; also acts as a heartbeat and a cancellation check."""
        with self._session_factory() as s:
            res = s.execute(
                update(Job)
                .where(Job.id == self.job_id, Job.status == JobStatus.RUNNING)
                .values(
                    progress=max(0, min(100, percent)),
                    message=message[:500],
                    heartbeat_at=func.now(),
                )
            )
            s.commit()
        if res.rowcount == 0:
            raise JobCancelledError(str(self.job_id))
