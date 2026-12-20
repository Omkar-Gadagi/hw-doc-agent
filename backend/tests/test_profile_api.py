from fastapi.testclient import TestClient

from app.worker import Worker
from tests.test_extractors import SAMPLES


def _upload_samples(client: TestClient, auth: dict[str, str], pid: str) -> None:
    files = [
        ("files", (p.name, p.read_bytes(), "application/octet-stream"))
        for p in sorted(SAMPLES.iterdir())
    ]
    body = client.post(f"/api/projects/{pid}/files", files=files, headers=auth).json()
    assert len(body["uploaded"]) == 9, body


def test_extract_profile_job_creates_versions(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    pid = project["id"]
    assert client.get(f"/api/projects/{pid}/profile", headers=auth).status_code == 404

    _upload_samples(client, auth, pid)
    worker = Worker(settings, session_factory)
    worker.refresh_llm = lambda: None
    worker.recover = lambda: None

    job = client.post(f"/api/projects/{pid}/jobs", json={"type": "extract_profile"}, headers=auth)
    assert job.status_code == 201
    assert worker.tick()
    done = client.get(f"/api/jobs/{job.json()['id']}", headers=auth).json()
    assert done["status"] == "succeeded", done
    assert done["result"]["version"] == 1
    assert done["result"]["stats"]["pins"] == 11

    latest = client.get(f"/api/projects/{pid}/profile", headers=auth).json()
    assert latest["version"] == 1 and latest["status"] == "draft"
    prof = latest["profile"]
    assert prof["fields"]["power.input_voltage"]["value"] == {
        "min": 9.0,
        "typ": 24.0,
        "max": 36.0,
        "unit": "V",
    }
    assert prof["fields"]["environmental.operating_temperature"]["status"] == "conflict"
    src = prof["fields"]["power.input_voltage"]["observations"][0]["source"]
    assert src["file_name"] == "electrical_specs.xlsx" and src["locator"].startswith("sheet=")

    # Re-extraction makes a new immutable version
    client.post(f"/api/projects/{pid}/jobs", json={"type": "extract_profile"}, headers=auth)
    assert worker.tick()
    versions = client.get(f"/api/projects/{pid}/profile/versions", headers=auth).json()
    assert [v["version"] for v in versions] == [2, 1]
    assert (
        client.get(f"/api/projects/{pid}/profile/versions/1", headers=auth).json()["version"] == 1
    )

    dl = client.get(f"/api/projects/{pid}/profile/versions/2/download", headers=auth)
    assert dl.status_code == 200
    assert "Hardware_Profile_v2.json" in dl.headers["content-disposition"]
    assert dl.json()["schema_version"] == "1.3"


def test_extract_without_files_fails_cleanly(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    worker = Worker(settings, session_factory)
    worker.refresh_llm = lambda: None
    worker.recover = lambda: None
    job = client.post(
        f"/api/projects/{project['id']}/jobs", json={"type": "extract_profile"}, headers=auth
    ).json()
    assert worker.tick()
    j = client.get(f"/api/jobs/{job['id']}", headers=auth).json()
    assert j["status"] == "queued" and "Upload files" in j["error"]  # will retry, then fail


def test_word_excel_and_gerber_upload_to_profile(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    """The same path the web app uses, with files in another company's style."""
    pid = project["id"]
    folder = SAMPLES.parent / "company-style-bmu"
    files = [
        ("files", (p.name, p.read_bytes(), "application/octet-stream")) for p in folder.iterdir()
    ]
    body = client.post(f"/api/projects/{pid}/files", files=files, headers=auth).json()
    assert len(body["uploaded"]) == 7, body
    assert "gerber" in {f["kind"] for f in body["uploaded"]}
    worker = Worker(settings, session_factory)
    worker.refresh_llm = lambda: None
    worker.recover = lambda: None
    client.post(f"/api/projects/{pid}/jobs", json={"type": "extract_profile"}, headers=auth)
    assert worker.tick()
    prof = client.get(f"/api/projects/{pid}/profile", headers=auth).json()["profile"]
    assert prof["fields"]["product.model"]["display"] == "BMU-200"
    assert prof["tables"][0]["kind"] == "wiring"
    assert prof["warnings"] == []
