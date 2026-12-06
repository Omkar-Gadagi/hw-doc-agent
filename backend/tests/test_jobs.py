from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.jobs import queue
from app.jobs.context import JobContext
from app.jobs.registry import register
from app.models import Job, JobStatus
from app.worker import Worker, run_job

CALLS: list[str] = []


@register("test_flaky", max_attempts=2)
def _flaky(ctx: JobContext) -> dict[str, Any]:
    CALLS.append("flaky")
    raise RuntimeError("boom")


@register("test_needs_llm", requires_llm=True)
def _needs_llm(ctx: JobContext) -> dict[str, Any]:
    return {"ok": True}


@register("test_cancel_me")
def _cancel_me(ctx: JobContext) -> dict[str, Any]:
    with ctx.session() as s:
        s.execute(update(Job).where(Job.id == ctx.job_id).values(status=JobStatus.CANCELLED))
        s.commit()
    ctx.progress(50, "should raise")
    return {"unreachable": True}


@pytest.fixture
def worker(settings, session_factory: sessionmaker[Session]) -> Worker:
    w = Worker(settings, session_factory)
    w.refresh_llm = lambda: None  # tests set llm_available directly
    w.recover = lambda: None
    return w


def _make_ready(db: Session) -> None:
    """Clear retry backoff so requeued jobs can be claimed immediately."""
    db.execute(text("UPDATE jobs SET run_after = now() - interval '1 second'"))
    db.commit()


def test_job_api_and_inventory(
    client: TestClient, auth: dict[str, str], project: dict, worker: Worker, db: Session
) -> None:
    pid = project["id"]
    client.post(
        f"/api/projects/{pid}/files",
        files=[
            ("files", ("BOM.csv", b"a,b\n1,2\n", "text/csv")),
            ("files", ("MAX3485.pdf", b"%PDF fake", "application/pdf")),
        ],
        headers=auth,
    )
    types = {t["type"] for t in client.get("/api/job-types", headers=auth).json()}
    assert {"file_inventory", "llm_ping"} <= types

    bad = client.post(f"/api/projects/{pid}/jobs", json={"type": "nope"}, headers=auth)
    assert bad.status_code == 400

    created = client.post(
        f"/api/projects/{pid}/jobs", json={"type": "file_inventory"}, headers=auth
    )
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert created.json()["status"] == "queued"

    assert worker.tick() is True
    job = client.get(f"/api/jobs/{job_id}", headers=auth).json()
    assert job["status"] == "succeeded", job
    assert job["progress"] == 100
    assert job["result"]["files"] == 2
    assert job["result"]["by_kind"] == {"bom": 1, "datasheet": 1}
    assert job["result"]["missing"] == [] and job["result"]["corrupted"] == []

    assert worker.tick() is False  # queue empty
    listed = client.get(f"/api/projects/{pid}/jobs", headers=auth).json()
    assert [j["id"] for j in listed] == [job_id]

    assert client.post(f"/api/jobs/{job_id}/cancel", headers=auth).status_code == 409


def test_retry_then_fail(db: Session, worker: Worker) -> None:
    CALLS.clear()
    job = queue.enqueue(db, "test_flaky")
    assert worker.tick()
    db.refresh(job)
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 1
    assert "boom" in (job.error or "")
    assert worker.tick() is False  # backoff: not runnable yet

    _make_ready(db)
    assert worker.tick()
    db.refresh(job)
    assert job.status == JobStatus.FAILED
    assert job.attempts == 2
    assert job.finished_at is not None
    assert CALLS == ["flaky", "flaky"]


def test_llm_jobs_wait_until_backend_is_up(db: Session, worker: Worker) -> None:
    llm_job = queue.enqueue(db, "test_needs_llm")
    assert llm_job.requires_llm

    worker.llm_available = False
    assert worker.tick() is False
    queue.sync_llm_waiting(db, llm_available=False)
    db.refresh(llm_job)
    assert llm_job.status == JobStatus.WAITING_FOR_LLM
    assert "Kaggle" in llm_job.message

    queue.sync_llm_waiting(db, llm_available=True)
    worker.llm_available = True
    assert worker.tick()
    db.refresh(llm_job)
    assert llm_job.status == JobStatus.SUCCEEDED


def test_cancel_queued_and_running(db: Session, worker: Worker, settings) -> None:
    queued = queue.enqueue(db, "test_needs_llm")
    assert queue.cancel(db, queued)
    assert queued.status == JobStatus.CANCELLED
    assert not queue.cancel(db, queued)

    running = queue.enqueue(db, "test_cancel_me")
    assert worker.tick()
    db.refresh(running)
    assert running.status == JobStatus.CANCELLED
    assert running.result is None


def test_recover_stale_jobs(db: Session, session_factory) -> None:
    job = queue.enqueue(db, "file_inventory", project_id=None)
    claimed = queue.claim_next(db, "dead-worker", llm_available=False)
    assert claimed is not None and claimed.id == job.id
    db.execute(text("UPDATE jobs SET heartbeat_at = now() - interval '1 hour'"))
    db.commit()

    assert queue.recover_stale(db, timeout_seconds=60) == 1
    db.refresh(job)
    assert job.status == JobStatus.QUEUED
    assert job.locked_by is None


def test_skip_locked_two_workers_never_share_a_job(session_factory) -> None:
    with session_factory() as s:
        queue.enqueue(s, "file_inventory")
    with session_factory() as a, session_factory() as b:
        # Worker A locks the row inside an open transaction; B must skip it.
        locked = a.scalars(select(Job).with_for_update(skip_locked=True)).first()
        assert locked is not None
        assert queue.claim_next(b, "worker-b", llm_available=True) is None
        a.rollback()


def test_unknown_type_in_table_fails_without_retry(db: Session, session_factory, settings) -> None:
    job = Job(type="ghost_type", max_attempts=3)
    db.add(job)
    db.commit()
    claimed = queue.claim_next(db, "w", llm_available=False)
    assert claimed is not None
    run_job(claimed, session_factory, settings)
    db.refresh(job)
    assert job.status == JobStatus.FAILED
    assert "ghost_type" in (job.error or "")
