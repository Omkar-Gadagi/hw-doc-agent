"""Phase 6 through the API: Gate 2 review of a generated document (edit, omit, regenerate,
approve, freeze, supersede) and export in every format."""

import io

import docx
import pymupdf
from fastapi.testclient import TestClient

from app.jobs import handlers
from app.llm.client import ChatResult
from tests.test_gate1_api import TEMP, _extract, _worker
from tests.test_profile_api import _upload_samples

GOOD = "The {{product.name}} runs from {{power.input_voltage}}."


def _setup(client, auth, pid, settings, session_factory, monkeypatch, replies=None):
    """Samples -> approved profile v1 -> generated datasheet v1. Returns (worker, doc, prompts)."""
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    worker.llm_available = True
    _extract(client, auth, pid, worker)
    base = f"/api/projects/{pid}/profile/versions/1"
    client.put(f"{base}/decisions/{TEMP}", json={"action": "accept"}, headers=auth)
    assert client.post(f"{base}/approve", json={}, headers=auth).status_code == 200

    prompts: list[str] = []
    queue_ = list(replies or [])

    def fake_chat(_settings, messages, **_kw) -> ChatResult:
        prompts.append(messages[-1]["content"])
        return ChatResult(queue_.pop(0) if queue_ else GOOD, "stub", 40, 8)

    monkeypatch.setattr(handlers, "chat_completion", fake_chat)
    client.post(f"/api/projects/{pid}/documents", json={"kind": "datasheet"}, headers=auth)
    assert worker.tick()
    docs = client.get(f"/api/projects/{pid}/documents", headers=auth).json()
    doc = client.get(f"/api/documents/{docs[0]['id']}", headers=auth).json()
    return worker, doc, prompts


def test_gate2_review_flow(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    # The overview fails the check twice (typed values), so the document needs attention
    worker, doc, prompts = _setup(
        client, auth, pid, settings, session_factory, monkeypatch,
        replies=["It takes 5 to 60 V.", "Still 5 to 60 V."],
    )  # fmt: skip
    did = doc["id"]
    assert doc["review_status"] == "draft" and doc["status"] == "needs_attention"
    assert doc["open_items"] == ["Overview"] and doc["latest_approved_profile"] == 1
    views = next(s for s in doc["sections"] if s["id"] == "views")
    assert views["kind"] == "figure" and "](file:" in views["markdown"]  # PCB_top.png
    assert "## Product views" in doc["markdown"]

    # Approval is blocked while a section failed
    r = client.post(f"/api/documents/{did}/approve", json={}, headers=auth)
    assert r.status_code == 409 and r.json()["detail"]["open_items"] == ["Overview"]

    # A hand edit must follow the value rules
    url = f"/api/documents/{did}/sections/overview"
    r = client.put(url, json={"text": "Runs from 5 to 60 V."}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"]["issues"]
    r = client.put(url, json={"text": GOOD, "note": "fixed range"}, headers=auth)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["status"] == "ready" and doc["open_items"] == []
    assert "RS485 Industrial Gateway runs from" in doc["markdown"]
    assert doc["revisions"][0]["action"] == "edit" and doc["revisions"][0]["note"] == "fixed range"
    table = client.put(
        f"/api/documents/{did}/sections/electrical", json={"text": "x"}, headers=auth
    )
    assert table.status_code == 422

    # Omit and include a section
    r = client.post(f"/api/documents/{did}/sections/applications/omit", json={}, headers=auth)
    assert "## Typical applications" not in r.json()["markdown"]
    r = client.post(
        f"/api/documents/{did}/sections/applications/omit", json={"omit": False}, headers=auth
    )
    assert "## Typical applications" in r.json()["markdown"]

    # Regenerate one section with a reviewer request
    job = client.post(
        f"/api/documents/{did}/sections/features/regenerate",
        json={"instructions": "Mention DIN rail mounting first."},
        headers=auth,
    )
    assert job.status_code == 201 and job.json()["type"] == "regenerate_section"
    worker.llm_available = False
    assert not worker.tick()  # waits for the LLM like any generation
    worker.llm_available = True
    assert worker.tick()
    assert client.get(f"/api/jobs/{job.json()['id']}", headers=auth).json()["status"] == "succeeded"
    assert "REVIEWER REQUEST" in prompts[-1] and "DIN rail" in prompts[-1]
    doc = client.get(f"/api/documents/{did}", headers=auth).json()
    feat = next(s for s in doc["sections"] if s["id"] == "features")
    assert feat["revisions"] == 1 and feat["original_markdown"]
    assert doc["revisions"][0]["action"] == "regenerate"

    # A regeneration started before a hand edit doesn't overwrite it
    stale = client.post(f"/api/documents/{did}/sections/features/regenerate", json={}, headers=auth)
    client.put(f"/api/documents/{did}/sections/features", json={"text": GOOD}, headers=auth)
    assert worker.tick()
    j = client.get(f"/api/jobs/{stale.json()['id']}", headers=auth).json()
    assert j["status"] in ("queued", "failed") and "changed while" in (j["error"] or "")

    # Approve: stats recorded, document frozen
    r = client.post(f"/api/documents/{did}/approve", json={"note": "Rev B release"}, headers=auth)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["review_status"] == "approved" and doc["approved_by"] and doc["approval_note"]
    stats = doc["review_stats"]
    assert stats["edits"] == 2 and stats["regenerations"] == 1 and stats["changed_sections"] == 1
    assert "reviewed and approved at Gate 2" in doc["markdown"]
    assert client.put(url, json={"text": GOOD}, headers=auth).status_code == 409
    assert (
        client.post(
            f"/api/documents/{did}/sections/features/regenerate", json={}, headers=auth
        ).status_code
        == 409
    )

    # A newer approved version supersedes it
    client.post(f"/api/projects/{pid}/documents", json={"kind": "datasheet"}, headers=auth)
    assert worker.tick()
    v2 = client.get(f"/api/projects/{pid}/documents", headers=auth).json()[0]
    assert v2["version"] == 2 and v2["review_status"] == "draft"
    assert (
        client.post(f"/api/documents/{v2['id']}/approve", json={}, headers=auth).status_code == 200
    )
    old = client.get(f"/api/documents/{did}", headers=auth).json()
    assert old["review_status"] == "superseded"


def test_approval_needs_the_latest_profile(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    worker, doc, _ = _setup(client, auth, pid, settings, session_factory, monkeypatch)
    # Approve profile v2: the document was written from v1
    _extract(client, auth, pid, worker)
    base = f"/api/projects/{pid}/profile/versions/2"
    client.put(f"{base}/decisions/{TEMP}", json={"action": "accept"}, headers=auth)
    assert client.post(f"{base}/approve", json={}, headers=auth).status_code == 200
    r = client.post(f"/api/documents/{doc['id']}/approve", json={}, headers=auth)
    assert r.status_code == 409 and "v2 is approved now" in r.json()["detail"]


def test_exports(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    _, doc, _ = _setup(client, auth, pid, settings, session_factory, monkeypatch)
    url = f"/api/documents/{doc['id']}/export"

    md = client.get(url, params={"format": "md"}, headers=auth)
    assert md.status_code == 200 and md.text.startswith("> **DRAFT")
    assert "](PCB_top.png)" in md.text
    assert md.headers["content-disposition"].endswith('_datasheet_v1_DRAFT.md"')

    html = client.get(url, params={"format": "html"}, headers=auth)
    assert html.headers["content-type"].startswith("text/html") and "data:image/png" in html.text

    pdf = client.get(url, params={"format": "pdf"}, headers=auth)
    assert pdf.headers["content-type"] == "application/pdf"
    text = "".join(p.get_text() for p in pymupdf.open("pdf", pdf.content))
    assert "RS485 Industrial Gateway" in text and "DRAFT" in text

    word = client.get(url, params={"format": "docx"}, headers=auth)
    d = docx.Document(io.BytesIO(word.content))
    assert d.tables and len(d.inline_shapes) == 1

    assert client.get(url, params={"format": "rtf"}, headers=auth).status_code == 422

    client.post(f"/api/documents/{doc['id']}/approve", json={}, headers=auth)
    final = client.get(url, params={"format": "md"}, headers=auth)
    assert "DRAFT" not in final.text and final.headers["content-disposition"].endswith('_v1.md"')
