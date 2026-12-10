"""Phase 5 through the queue and API: vision jobs wait for the vision backend only, and
analyze_images stores readings, then a new extraction turns them into suggestions."""

import json
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.jobs import handlers, queue
from app.jobs.context import JobContext
from app.jobs.registry import register
from app.llm.client import ChatResult
from app.models import JobStatus
from tests.test_gate1_api import _worker
from tests.test_profile_api import _upload_samples
from tests.test_vision import BOARD


@register("test_needs_vlm", requires_vlm=True)
def _needs_vlm(ctx: JobContext) -> dict[str, Any]:
    return {"ok": True}


def test_vision_jobs_wait_for_the_vision_backend_only(
    db: Session, settings, session_factory
) -> None:
    worker = _worker(settings, session_factory)
    job = queue.enqueue(db, "test_needs_vlm")
    assert job.requires_llm and job.llm_backend == "vision"

    worker.llm_available, worker.vlm_available = True, False  # text model up, vision down
    assert not worker.tick()
    queue.sync_llm_waiting(db, llm_available=True, vlm_available=False)
    db.refresh(job)
    assert job.status == JobStatus.WAITING_FOR_LLM and "vision model" in job.message

    queue.sync_llm_waiting(db, llm_available=False, vlm_available=True)
    worker.llm_available, worker.vlm_available = False, True
    assert worker.tick()
    db.refresh(job)
    assert job.status == JobStatus.SUCCEEDED


def test_analyze_images_flow(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    worker.llm_available = worker.vlm_available = True

    calls: list[str] = []

    def fake_vision(_settings, prompt: str, png: bytes) -> ChatResult:
        assert png.startswith(b"\x89PNG")
        if "close-up" in prompt:  # the zoom pass re-reads each part; not counted here
            return ChatResult('{"text": "", "label": ""}', "fake-vl")
        calls.append(prompt)
        return ChatResult("Here you go:\n" + json.dumps(BOARD), "fake-vl")

    monkeypatch.setattr(handlers, "vision_completion", fake_vision)

    job = client.post(
        f"/api/projects/{pid}/jobs", json={"type": "analyze_images"}, headers=auth
    ).json()
    assert job["requires_llm"]
    assert worker.tick()
    done = client.get(f"/api/jobs/{job['id']}", headers=auth).json()
    assert done["status"] == "succeeded", done
    res = done["result"]
    assert res["analyzed"] == 1 and res["failed"] == 0 and res["extract_job_id"]
    assert len(calls) == 1  # one image; the sample PDFs have text layers

    rows = client.get(f"/api/projects/{pid}/image-analyses", headers=auth).json()
    assert [(r["file_name"], r["status"], r["current"], r["type"]) for r in rows] == [
        ("PCB_top.png", "ok", True, "image")
    ]

    # The queued extraction picks the reading up
    assert worker.tick()
    v = client.get(f"/api/projects/{pid}/profile", headers=auth).json()
    p = v["profile"]
    assert p["fields"]["ui.leds"]["status"] == "ai_suggested"
    assert "ui.leds" in v["open_items"] and "ui.buttons" in v["open_items"]
    assert p["images"][0]["file_name"] == "PCB_top.png" and p["stats"]["image_mismatches"] == 2

    # Nothing new to read: no model call; force reads again
    again = client.post(f"/api/projects/{pid}/jobs", json={"type": "analyze_images"}, headers=auth)
    assert worker.tick()
    r = client.get(f"/api/jobs/{again.json()['id']}", headers=auth).json()["result"]
    assert r["analyzed"] == 0 and r["extract_job_id"] is None and len(calls) == 1
    client.post(
        f"/api/projects/{pid}/jobs",
        json={"type": "analyze_images", "payload": {"force": True}},
        headers=auth,
    )
    assert worker.tick()
    assert len(calls) == 2


def test_unusable_reply_is_recorded_not_fatal(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    worker.vlm_available = True
    monkeypatch.setattr(
        handlers, "vision_completion", lambda *_a, **_k: ChatResult("I can't see anything.", "fake")
    )
    job = client.post(f"/api/projects/{pid}/jobs", json={"type": "analyze_images"}, headers=auth)
    assert worker.tick()
    res = client.get(f"/api/jobs/{job.json()['id']}", headers=auth).json()
    assert res["status"] == "succeeded" and res["result"]["failed"] == 1
    rows = client.get(f"/api/projects/{pid}/image-analyses", headers=auth).json()
    assert rows[0]["status"] == "failed" and "No JSON" in rows[0]["error"]
