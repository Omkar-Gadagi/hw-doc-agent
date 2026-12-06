import hashlib
import io
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import get_settings


def test_health(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_login_and_protection(client: TestClient, auth: dict[str, str]) -> None:
    bad = client.post("/api/auth/login", json={"username": "tester", "password": "nope"})
    assert bad.status_code == 401
    assert client.get("/api/projects").status_code == 401
    garbage = {"Authorization": "Bearer not-a-token"}
    assert client.get("/api/projects", headers=garbage).status_code == 401
    assert client.get("/api/auth/me", headers=auth).json() == {"username": "tester"}


def test_project_crud(client: TestClient, auth: dict[str, str]) -> None:
    created = client.post(
        "/api/projects", json={"name": "  CM5 Carrier ", "description": "d"}, headers=auth
    )
    assert created.status_code == 201
    pid = created.json()["id"]
    assert created.json()["name"] == "CM5 Carrier"

    listed = client.get("/api/projects", headers=auth).json()
    assert [(p["id"], p["file_count"]) for p in listed] == [(pid, 0)]

    patched = client.patch(f"/api/projects/{pid}", json={"name": "CM5 IO"}, headers=auth)
    assert patched.json()["name"] == "CM5 IO"

    assert client.post("/api/projects", json={"name": ""}, headers=auth).status_code == 422
    assert client.delete(f"/api/projects/{pid}", headers=auth).status_code == 204
    assert client.get(f"/api/projects/{pid}", headers=auth).status_code == 404


def _upload(client: TestClient, auth: dict[str, str], pid: str, *files: tuple[str, bytes]):
    return client.post(
        f"/api/projects/{pid}/files",
        files=[
            ("files", (name, io.BytesIO(data), "application/octet-stream")) for name, data in files
        ],
        headers=auth,
    )


def test_upload_detects_kind_dedupes_and_rejects(
    client: TestClient, auth: dict[str, str], project: dict
) -> None:
    pid = project["id"]
    bom = b"Ref,Value,Footprint\nU1,MAX3485,SOIC-8\n"
    resp = _upload(
        client,
        auth,
        pid,
        ("Gateway_BOM.csv", bom),
        ("bom_copy.csv", bom),  # same bytes -> duplicate
        ("virus.exe", b"MZ"),
        ("empty.csv", b""),
        ("C:\\Users\\eng\\pinout.xlsx", b"fake-xlsx"),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    uploaded = {f["original_name"]: f for f in body["uploaded"]}
    assert set(uploaded) == {"Gateway_BOM.csv", "pinout.xlsx"}
    assert uploaded["Gateway_BOM.csv"]["kind"] == "bom"
    assert uploaded["Gateway_BOM.csv"]["sha256"] == hashlib.sha256(bom).hexdigest()
    assert uploaded["pinout.xlsx"]["kind"] == "pin_mapping"

    assert [d["filename"] for d in body["duplicates"]] == ["bom_copy.csv"]
    assert body["duplicates"][0]["existing_file_id"] == uploaded["Gateway_BOM.csv"]["id"]
    assert {r["filename"] for r in body["rejected"]} == {"virus.exe", "empty.csv"}

    # Re-uploading the same file in a later request is also a duplicate
    again = _upload(client, auth, pid, ("Gateway_BOM.csv", bom)).json()
    assert len(again["duplicates"]) == 1

    listed = client.get(f"/api/projects/{pid}/files", headers=auth).json()
    assert len(listed) == 2
    assert client.get("/api/projects", headers=auth).json()[0]["file_count"] == 2

    # Only the two accepted files exist on disk (duplicates/rejects cleaned up)
    on_disk = list((Path(get_settings().storage_dir) / pid).iterdir())
    assert len(on_disk) == 2


def test_upload_too_large(client: TestClient, auth: dict[str, str], project: dict) -> None:
    settings = get_settings()
    original = settings.max_upload_mb
    settings.max_upload_mb = 0  # every non-empty file is too large
    try:
        body = _upload(client, auth, project["id"], ("spec.xlsx", b"x" * 10)).json()
    finally:
        settings.max_upload_mb = original
    assert body["uploaded"] == []
    assert "Larger than" in body["rejected"][0]["reason"]


def test_file_patch_download_delete(
    client: TestClient, auth: dict[str, str], project: dict
) -> None:
    data = b"%PDF-1.4 fake datasheet"
    f = _upload(client, auth, project["id"], ("MAX3485.pdf", data)).json()["uploaded"][0]
    assert f["kind"] == "datasheet"

    patched = client.patch(f"/api/files/{f['id']}", json={"kind": "schematic"}, headers=auth)
    assert patched.json()["kind"] == "schematic"
    bad = client.patch(f"/api/files/{f['id']}", json={"kind": "banana"}, headers=auth)
    assert bad.status_code == 422

    dl = client.get(f"/api/files/{f['id']}/content", headers=auth)
    assert dl.status_code == 200
    assert dl.content == data

    assert client.delete(f"/api/files/{f['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/files/{f['id']}/content", headers=auth).status_code == 404
    assert list((Path(get_settings().storage_dir) / project["id"]).iterdir()) == []


def test_delete_project_removes_files_from_disk(
    client: TestClient, auth: dict[str, str], project: dict
) -> None:
    _upload(client, auth, project["id"], ("README.md", b"# board"))
    proj_dir = Path(get_settings().storage_dir) / project["id"]
    assert proj_dir.exists()
    client.delete(f"/api/projects/{project['id']}", headers=auth)
    assert not proj_dir.exists()


def test_llm_status_unconfigured(client: TestClient, auth: dict[str, str]) -> None:
    body = client.get("/api/llm/status", headers=auth).json()
    assert body["text"] == {"configured": False, "available": False, "model": "qwen3-14b"}
    assert body["vision"]["configured"] is False
