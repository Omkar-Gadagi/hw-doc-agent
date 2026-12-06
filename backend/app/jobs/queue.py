"""Postgres-backed job queue: enqueue, claim (FOR UPDATE SKIP LOCKED), finish, retry, recover.

No Redis: the jobs table is the queue, and any number of workers can poll it safely.
"""

import logging
import traceback
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.jobs.registry import get_spec
from app.models.job import TERMINAL_STATUSES, Job, JobStatus

log = logging.getLogger(__name__)

RETRY_BASE_SECONDS = 5
RETRY_MAX_SECONDS = 300


def enqueue(
    db: Session,
    job_type: str,
    *,
    project_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> Job:
    """Create a queued job. Raises UnknownJobTypeError for unregistered types."""
    spec = get_spec(job_type)
    job = Job(
        type=job_type,
        project_id=project_id,
        payload=payload or {},
        requires_llm=spec.requires_llm,
        max_attempts=spec.max_attempts,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def claim_next(db: Session, worker_id: str, *, llm_available: bool) -> Job | None:
    """Atomically take the oldest runnable job and mark it running."""
    stmt = (
        select(Job)
        .where(Job.status == JobStatus.QUEUED, Job.run_after <= func.now())
        .order_by(Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if not llm_available:
        stmt = stmt.where(Job.requires_llm.is_(False))
    job = db.scalars(stmt).first()
    if job is None:
        db.rollback()
        return None
    job.status = JobStatus.RUNNING
    job.locked_by = worker_id
    job.attempts += 1
    job.started_at = func.now()
    job.heartbeat_at = func.now()
    job.progress = 0
    job.message = ""
    db.commit()
    db.refresh(job)
    return job


def heartbeat(db: Session, job_id: uuid.UUID) -> None:
    db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING)
        .values(heartbeat_at=func.now())
    )
    db.commit()


def mark_succeeded(db: Session, job_id: uuid.UUID, result: dict[str, Any]) -> bool:
    res = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING)
        .values(
            status=JobStatus.SUCCEEDED,
            result=result,
            error=None,
            progress=100,
            message="",
            locked_by=None,
            finished_at=func.now(),
        )
    )
    db.commit()
    return res.rowcount == 1


def retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * 2 ** max(0, attempts - 1)))


def mark_failed(db: Session, job_id: uuid.UUID, exc: BaseException) -> JobStatus | None:
    """Requeue with backoff if attempts remain, otherwise fail. Returns the new status."""
    job = db.get(Job, job_id, with_for_update=True)
    if job is None or job.status != JobStatus.RUNNING:
        db.rollback()
        return None
    job.error = "".join(traceback.format_exception_only(exc)).strip()[:4000]
    job.locked_by = None
    if job.attempts < job.max_attempts:
        job.status = JobStatus.QUEUED
        job.run_after = func.now() + retry_delay(job.attempts)
        job.message = f"Retrying after error (attempt {job.attempts}/{job.max_attempts})"
    else:
        job.status = JobStatus.FAILED
        job.finished_at = func.now()
    db.commit()
    return job.status


def cancel(db: Session, job: Job) -> bool:
    """Cancel a job that hasn't finished. Running handlers notice at their next progress()."""
    if job.status in TERMINAL_STATUSES:
        return False
    job.status = JobStatus.CANCELLED
    job.message = ""
    job.finished_at = func.now()
    job.locked_by = None
    db.commit()
    db.refresh(job)
    return True


def sync_llm_waiting(db: Session, *, llm_available: bool) -> int:
    """Move LLM jobs between queued <-> waiting_for_llm so the UI shows why they're idle."""
    if llm_available:
        stmt = (
            update(Job)
            .where(Job.status == JobStatus.WAITING_FOR_LLM)
            .values(status=JobStatus.QUEUED, message="")
        )
    else:
        stmt = (
            update(Job)
            .where(Job.status == JobStatus.QUEUED, Job.requires_llm.is_(True))
            .values(
                status=JobStatus.WAITING_FOR_LLM,
                message="Waiting for the LLM backend (start the Kaggle session)",
            )
        )
    res = db.execute(stmt)
    db.commit()
    return res.rowcount


def recover_stale(db: Session, timeout_seconds: int) -> int:
    """Requeue (or fail) running jobs whose worker stopped sending heartbeats."""
    cutoff = func.now() - timedelta(seconds=timeout_seconds)
    stale = db.scalars(
        select(Job)
        .where(
            Job.status == JobStatus.RUNNING,
            or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < cutoff),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for job in stale:
        log.warning("Recovering stale job %s (worker %s)", job.id, job.locked_by)
        job.locked_by = None
        job.error = "Worker stopped responding"
        if job.attempts < job.max_attempts:
            job.status = JobStatus.QUEUED
            job.message = "Requeued after worker stopped responding"
        else:
            job.status = JobStatus.FAILED
            job.finished_at = func.now()
    db.commit()
    return len(stale)
