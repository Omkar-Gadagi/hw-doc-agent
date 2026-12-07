"""Background worker: `python -m app.worker`.

Polls the jobs table, runs one job at a time, sends heartbeats, retries failures,
recovers jobs from dead workers, and parks LLM jobs while the LLM backend is offline.
"""

import logging
import os
import signal
import socket
import threading
import time
import uuid

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.jobs import queue
from app.jobs.context import JobCancelledError, JobContext
from app.jobs.registry import UnknownJobTypeError, get_spec
from app.llm.health import check_endpoint
from app.models.job import Job

log = logging.getLogger("hwdoc.worker")

HEARTBEAT_SECONDS = 30
STALE_CHECK_SECONDS = 60


class _Heartbeat(threading.Thread):
    """Keeps heartbeat_at fresh while a handler runs, even if it never reports progress."""

    def __init__(self, session_factory: sessionmaker[Session], job_id: uuid.UUID) -> None:
        super().__init__(daemon=True)
        self._sf = session_factory
        self._job_id = job_id
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.wait(HEARTBEAT_SECONDS):
            try:
                with self._sf() as s:
                    queue.heartbeat(s, self._job_id)
            except Exception:
                log.exception("heartbeat failed for job %s", self._job_id)

    def stop(self) -> None:
        self._stop_event.set()


def run_job(job: Job, session_factory: sessionmaker[Session], settings: Settings) -> None:
    log.info("Running job %s (%s), attempt %d", job.id, job.type, job.attempts)
    ctx = JobContext(
        job_id=job.id,
        project_id=job.project_id,
        payload=job.payload,
        session_factory=session_factory,
        settings=settings,
    )
    hb = _Heartbeat(session_factory, job.id)
    hb.start()
    try:
        spec = get_spec(job.type)
        result = spec.handler(ctx)
    except JobCancelledError:
        log.info("Job %s was cancelled", job.id)
        return
    except UnknownJobTypeError as exc:
        with session_factory() as s:
            job_row = s.get(Job, job.id)
            if job_row is not None:
                job_row.max_attempts = job_row.attempts  # no point retrying
                s.commit()
            queue.mark_failed(s, job.id, exc)
        return
    except Exception as exc:
        log.exception("Job %s failed", job.id)
        with session_factory() as s:
            status = queue.mark_failed(s, job.id, exc)
        log.info("Job %s -> %s", job.id, status)
        return
    finally:
        hb.stop()

    with session_factory() as s:
        if queue.mark_succeeded(s, job.id, result):
            log.info("Job %s succeeded", job.id)


class Worker:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session]) -> None:
        self.settings = settings
        self.sf = session_factory
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}"
        self.llm_available = False
        self.vlm_available = False
        self._last_llm_check = float("-inf")
        self._last_stale_check = float("-inf")
        self._stop = threading.Event()

    def stop(self, *_: object) -> None:
        log.info("Stopping after current job...")
        self._stop.set()

    def refresh_llm(self) -> None:
        now = time.monotonic()
        checked = False
        if now - self._last_llm_check >= self.settings.llm_health_check_seconds:
            self._last_llm_check = now
            checked = True
            st = self.settings
            available = check_endpoint(st.llm_base_url, st.llm_api_key)
            if available != self.llm_available:
                log.info("LLM backend is now %s", "AVAILABLE" if available else "UNAVAILABLE")
            self.llm_available = available
            vlm = check_endpoint(st.vlm_base_url, st.vlm_api_key or st.llm_api_key)
            if vlm != self.vlm_available:
                log.info("Vision backend is now %s", "AVAILABLE" if vlm else "UNAVAILABLE")
            self.vlm_available = vlm
        # While offline, park newly queued model jobs right away so the UI says why they wait.
        if checked or not (self.llm_available and self.vlm_available):
            with self.sf() as s:
                queue.sync_llm_waiting(
                    s, llm_available=self.llm_available, vlm_available=self.vlm_available
                )

    def recover(self) -> None:
        now = time.monotonic()
        if now - self._last_stale_check < STALE_CHECK_SECONDS:
            return
        self._last_stale_check = now
        with self.sf() as s:
            queue.recover_stale(s, self.settings.job_heartbeat_timeout_seconds)

    def tick(self) -> bool:
        """One loop iteration. Returns True if a job was run."""
        self.refresh_llm()
        self.recover()
        with self.sf() as s:
            job = queue.claim_next(
                s,
                self.worker_id,
                llm_available=self.llm_available,
                vlm_available=self.vlm_available,
            )
        if job is None:
            return False
        run_job(job, self.sf, self.settings)
        return True

    def run_forever(self) -> None:
        log.info("Worker %s started", self.worker_id)
        while not self._stop.is_set():
            try:
                ran = self.tick()
            except Exception:
                log.exception("Worker loop error")
                ran = False
            if not ran:
                self._stop.wait(self.settings.worker_poll_seconds)
        log.info("Worker %s stopped", self.worker_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    worker = Worker(get_settings(), get_sessionmaker())
    signal.signal(signal.SIGINT, worker.stop)
    signal.signal(signal.SIGTERM, worker.stop)
    worker.run_forever()


if __name__ == "__main__":
    main()
