"""Phase 4 through the database and API: source indexing + hybrid search, and the
generate_document job (LLM stubbed) from request to downloadable Markdown."""

import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.jobs import handlers
from app.llm.client import ChatResult
from app.models import Project, ProjectFile, SourceChunk
from app.models.file import FileKind
from app.retrieval import store
from app.retrieval.store import IndexedFile, index_project, search
from tests.test_gate1_api import TEMP, _extract, _worker
from tests.test_profile_api import _upload_samples


def _files(db, pid: uuid.UUID, tmp_path: Path) -> list[IndexedFile]:
    a = tmp_path / "notes.md"
    a.write_text(
        "# Wiring\n\nTerminate the RS485 bus with 120 ohm at both ends.\n\n"
        "# Mounting\n\nThe unit clips onto a DIN rail.",
        encoding="utf-8",
    )
    b = tmp_path / "power.txt"
    b.write_text("Supply 24 V nominal. Reverse polarity protected.", encoding="utf-8")
    out = []
    for path, sha in ((a, "a1"), (b, "b1")):
        row = ProjectFile(
            project_id=pid,
            original_name=path.name,
            storage_key=path.name,
            size_bytes=path.stat().st_size,
            sha256=sha,
            kind=FileKind.EXISTING_DOC,
        )
        db.add(row)
        db.flush()
        out.append(IndexedFile(row.id, path.name, sha, path))
    db.commit()
    return out


def _project(db) -> uuid.UUID:
    p = Project(name="Search test")
    db.add(p)
    db.commit()
    return p.id


def test_index_and_full_text_search(db, tmp_path: Path) -> None:
    pid = _project(db)
    files = _files(db, pid, tmp_path)
    stats = index_project(db, pid, files)
    assert stats["added"] == stats["chunks"] >= 2 and stats["embedded"] == 0

    hits = search(db, pid, "rs485 termination")
    assert hits and hits[0].file_name == "notes.md" and "120 ohm" in hits[0].text
    assert search(db, pid, "polarity")[0].file_name == "power.txt"
    assert search(db, pid, "zzz") == []

    # Unchanged files are skipped; removed files lose their chunks; changed files re-chunk
    assert index_project(db, pid, files)["added"] == 0
    files[1] = IndexedFile(files[1].file_id, "power.txt", "b2", files[1].path)
    assert index_project(db, pid, files)["added"] == 1
    assert index_project(db, pid, files[:1])["chunks"] == stats["chunks"] - 1
    db.commit()


def test_vector_search_is_merged(db, tmp_path: Path, settings, monkeypatch) -> None:
    pid = _project(db)
    cfg = settings.model_copy(update={"embed_base_url": "http://embed.test/v1"})

    def fake_embed(_settings, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] if "DIN" in t or "fasten" in t else [0.0, 1.0, 0.0] for t in texts]

    monkeypatch.setattr(store, "embed", fake_embed)
    stats = index_project(db, pid, _files(db, pid, tmp_path), cfg)
    assert stats["embedded"] == stats["chunks"]
    assert db.query(SourceChunk).filter_by(project_id=pid, embedding_model=cfg.embed_model).count()

    # "fastening" matches no word in the files, so only the vector ranking finds the DIN text
    assert search(db, pid, "fastening") == []
    hits = search(db, pid, "fastening", settings=cfg)
    assert hits and "DIN rail" in hits[0].text
    db.commit()


def test_generate_document_flow(
    client: TestClient, auth: dict, project: dict, settings, session_factory, monkeypatch
) -> None:
    pid = project["id"]
    kinds = client.get("/api/document-kinds", headers=auth).json()
    assert [k["kind"] for k in kinds] == ["datasheet", "pin_wiring", "quick_start"]

    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    _extract(client, auth, pid, worker)

    # Needs an approved profile first
    r = client.post(f"/api/projects/{pid}/documents", json={"kind": "datasheet"}, headers=auth)
    assert r.status_code == 409
    r = client.post(f"/api/projects/{pid}/documents", json={"kind": "poem"}, headers=auth)
    assert r.status_code == 422

    base = f"/api/projects/{pid}/profile/versions/1"
    client.put(f"{base}/decisions/{TEMP}", json={"action": "accept"}, headers=auth)
    assert client.post(f"{base}/approve", json={}, headers=auth).status_code == 200

    prompts: list[str] = []

    def fake_chat(_settings, messages, **_kw) -> ChatResult:
        prompts.append(messages[1]["content"])
        return ChatResult("The {{product.name}} runs from {{power.input_voltage}}.", "stub", 50, 9)

    monkeypatch.setattr(handlers, "chat_completion", fake_chat)

    job = client.post(f"/api/projects/{pid}/documents", json={"kind": "datasheet"}, headers=auth)
    assert job.status_code == 201 and job.json()["type"] == "generate_document"

    # LLM offline: the job waits and is not claimed
    worker.llm_available = False
    assert not worker.tick()
    worker.llm_available = True
    assert worker.tick()
    done = client.get(f"/api/jobs/{job.json()['id']}", headers=auth).json()
    assert done["status"] == "succeeded", done
    res = done["result"]
    assert res["version"] == 1 and res["status"] == "ready" and res["chunks"] > 0
    assert any("CONTEXT from the product's own files" in p for p in prompts)

    docs = client.get(f"/api/projects/{pid}/documents", headers=auth).json()
    assert [(d["kind"], d["version"], d["profile_version"]) for d in docs] == [("datasheet", 1, 1)]
    doc = client.get(f"/api/documents/{docs[0]['id']}", headers=auth).json()
    assert "{{" not in doc["markdown"] and "RS485 Industrial Gateway" in doc["markdown"]
    prose = [s for s in doc["sections"] if s["kind"] == "prose"]
    assert prose and all(s["draft"] and s["sources"] for s in prose)

    dl = client.get(f"/api/documents/{docs[0]['id']}/download", headers=auth)
    assert dl.status_code == 200 and dl.text == doc["markdown"]
    assert dl.headers["content-disposition"].endswith('_datasheet_v1.md"')

    # A second run makes version 2
    client.post(f"/api/projects/{pid}/documents", json={"kind": "datasheet"}, headers=auth)
    assert worker.tick()
    docs = client.get(f"/api/projects/{pid}/documents", headers=auth).json()
    assert sorted(d["version"] for d in docs) == [1, 2]
    assert client.get(f"/api/documents/{uuid.uuid4()}", headers=auth).status_code == 404
