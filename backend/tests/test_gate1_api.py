"""Gate 1 end to end through the API: decide, approve, re-extract, diff, Change Log."""

from fastapi.testclient import TestClient

from app.worker import Worker
from tests.test_profile_api import _upload_samples

TEMP = "environmental.operating_temperature"


def _worker(settings, session_factory) -> Worker:
    w = Worker(settings, session_factory)
    w.refresh_llm = lambda: None
    w.recover = lambda: None
    return w


def _extract(client: TestClient, auth: dict, pid: str, worker: Worker) -> dict:
    job = client.post(f"/api/projects/{pid}/jobs", json={"type": "extract_profile"}, headers=auth)
    assert job.status_code == 201
    assert worker.tick()
    done = client.get(f"/api/jobs/{job.json()['id']}", headers=auth).json()
    assert done["status"] == "succeeded", done
    return done["result"]


def test_gate1_flow(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    pid = project["id"]
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    assert _extract(client, auth, pid, worker)["version"] == 1
    base = f"/api/projects/{pid}/profile/versions/1"

    v = client.get(base, headers=auth).json()
    assert v["status"] == "draft" and v["open_items"] == [TEMP]
    assert not v["can_approve"] and "1 item still needs a decision" in v["approve_blocker"]

    # Approval is blocked while the conflict is open
    r = client.post(f"{base}/approve", json={}, headers=auth)
    assert r.status_code == 409 and TEMP in r.json()["detail"]

    # Bad decisions are rejected with a reason
    r = client.put(
        f"{base}/decisions/power.input_voltage",
        json={"action": "edit", "input": "5 mA"},
        headers=auth,
    )
    assert r.status_code == 422 and "voltage" in r.json()["detail"]
    r = client.put(f"{base}/decisions/no.such.field", json={"action": "accept"}, headers=auth)
    assert r.status_code == 422

    # Resolve the conflict by choosing the README reading
    readme = next(
        o
        for o in v["profile"]["fields"][TEMP]["observations"]
        if o["source"]["file_name"] == "README.md"
    )
    choice = {
        "file_id": readme["source"]["file_id"],
        "locator": readme["source"]["locator"],
        "display": readme["display"],
    }
    v = client.put(
        f"{base}/decisions/{TEMP}", json={"action": "choose", "choice": choice}, headers=auth
    ).json()
    assert v["profile"]["fields"][TEMP]["status"] == "approved"
    assert v["profile"]["fields"][TEMP]["value"]["min"] == -20
    assert v["open_items"] == [] and v["can_approve"]

    # Undo and redo: decisions can be changed while the version is a draft
    v = client.delete(f"{base}/decisions/{TEMP}", headers=auth).json()
    assert v["open_items"] == [TEMP]
    client.put(f"{base}/decisions/{TEMP}", json={"action": "accept"}, headers=auth)
    v = client.put(
        f"{base}/decisions/product.model",
        json={"action": "edit", "input": "IGW-485C", "note": "confirmed with marketing"},
        headers=auth,
    ).json()
    assert v["profile"]["fields"]["product.model"]["status"] == "edited"
    assert {d["field_key"] for d in v["decisions"]} == {TEMP, "product.model"}
    assert v["decisions"][0]["decided_by"] == "tester"

    # Approve
    v = client.post(f"{base}/approve", json={"note": "First release"}, headers=auth).json()
    assert v["status"] == "approved" and v["approved_by"] == "tester"
    assert v["approval_note"] == "First release" and v["stats"]["open_items"] == 0
    assert all(f["status"] in ("approved", "edited") for f in v["profile"]["fields"].values())

    # Approved versions are frozen
    r = client.put(f"{base}/decisions/{TEMP}", json={"action": "accept"}, headers=auth)
    assert r.status_code == 409
    assert client.post(f"{base}/approve", json={}, headers=auth).status_code == 409

    # Change Log with one approved version
    log = client.get(f"/api/projects/{pid}/changelog", headers=auth).json()
    assert [e["version"] for e in log["entries"]] == [1] and log["entries"][0]["initial"]
    assert log["product"]  # product.name from the profile, else the project name

    # Re-extract: unchanged fields keep their decisions
    result = _extract(client, auth, pid, worker)
    assert result["version"] == 2 and result["decisions_carried"] == 2
    v2 = client.get(f"/api/projects/{pid}/profile/versions/2", headers=auth).json()
    assert v2["status"] == "draft" and v2["open_items"] == []
    assert all(d["carried_from"] == 1 for d in v2["decisions"])

    # Make v2 differ, approve, and check diff + Change Log
    client.put(
        f"/api/projects/{pid}/profile/versions/2/decisions/power.input_voltage",
        json={"action": "edit", "input": "9-48 V"},
        headers=auth,
    )
    d = client.get(f"/api/projects/{pid}/profile/diff?from=1&to=2", headers=auth).json()
    assert d["changes"] == 1 and d["diff"]["fields"][0]["key"] == "power.input_voltage"

    unreleased = client.get(f"/api/projects/{pid}/changelog?unreleased=true", headers=auth).json()
    assert unreleased["entries"][0]["unreleased"]

    client.post(f"/api/projects/{pid}/profile/versions/2/approve", json={}, headers=auth)
    versions = client.get(f"/api/projects/{pid}/profile/versions", headers=auth).json()
    assert [(x["version"], x["status"]) for x in versions] == [(2, "approved"), (1, "superseded")]

    log = client.get(f"/api/projects/{pid}/changelog", headers=auth).json()
    assert [e["version"] for e in log["entries"]] == [2, 1]
    assert "9 – 48 V" in log["markdown"]
    md = client.get(f"/api/projects/{pid}/changelog/download", headers=auth)
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "_Change_Log.md" in md.headers["content-disposition"]

    # Old drafts can't be approved once a newer version is approved
    _extract(client, auth, pid, worker)  # v3 draft
    client.post(f"/api/projects/{pid}/profile/versions/3/approve", json={}, headers=auth)
    # (v3 had everything carried, so it was approvable) -> v2 superseded
    assert client.get(base, headers=auth).json()["status"] == "superseded"

    # Downloads: reviewed by default, raw extraction on request
    raw = client.get(
        f"/api/projects/{pid}/profile/versions/1/download?extracted=true", headers=auth
    ).json()
    assert raw["fields"][TEMP]["status"] == "conflict"
    rev = client.get(f"/api/projects/{pid}/profile/versions/1/download", headers=auth).json()
    assert rev["fields"][TEMP]["status"] == "approved"


def test_old_draft_blocked_after_newer_approval(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    pid = project["id"]
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    _extract(client, auth, pid, worker)
    _extract(client, auth, pid, worker)
    client.put(
        f"/api/projects/{pid}/profile/versions/2/decisions/{TEMP}",
        json={"action": "accept"},
        headers=auth,
    )
    assert (
        client.post(
            f"/api/projects/{pid}/profile/versions/2/approve", json={}, headers=auth
        ).status_code
        == 200
    )
    client.put(
        f"/api/projects/{pid}/profile/versions/1/decisions/{TEMP}",
        json={"action": "accept"},
        headers=auth,
    )
    r = client.post(f"/api/projects/{pid}/profile/versions/1/approve", json={}, headers=auth)
    assert r.status_code == 409 and "newer version (v2)" in r.json()["detail"]


def test_precedence_api(
    client: TestClient, auth: dict[str, str], project: dict, settings, session_factory
) -> None:
    pid = project["id"]
    p = client.get(f"/api/projects/{pid}/precedence", headers=auth).json()
    env = next(c for c in p["categories"] if c["category"] == "environmental")
    assert env["order"][0] == "spec_sheet" and not env["customized"]
    assert len(p["kinds"]) == 11

    r = client.put(
        f"/api/projects/{pid}/precedence",
        json={"overrides": {"environmental": ["readme"]}},
        headers=auth,
    )
    env = next(c for c in r.json()["categories"] if c["category"] == "environmental")
    assert env["order"][0] == "readme" and env["customized"]

    bad = client.put(
        f"/api/projects/{pid}/precedence", json={"overrides": {"power": ["x"]}}, headers=auth
    )
    assert bad.status_code == 422

    # The next extraction uses the project's order
    _upload_samples(client, auth, pid)
    _extract(client, auth, pid, _worker(settings, session_factory))
    v = client.get(f"/api/projects/{pid}/profile", headers=auth).json()
    assert v["profile"]["fields"][TEMP]["observations"][0]["source"]["file_name"] == "README.md"

    r = client.put(
        f"/api/projects/{pid}/precedence", json={"overrides": {"environmental": None}}, headers=auth
    )
    env = next(c for c in r.json()["categories"] if c["category"] == "environmental")
    assert not env["customized"]
