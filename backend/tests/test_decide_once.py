"""Decide once at Gate 1: a check answered or a value left out applies to every document."""

import pytest

from app.docs.facts import build_facts
from app.docs.slots import check
from app.eval.score import load_dir
from app.profile.builder import build_profile
from app.profile.checks import CODE
from app.profile.questions import questions
from app.profile.review import CHECK_PREFIX, Decision, DecisionError, apply_decisions, finalize
from app.profile.review import validate as validate_decision
from tests.test_extractors import SAMPLES

TEMP = Decision(field_key="environmental.operating_temperature", action="accept", decided_by="t")


@pytest.fixture(scope="module")
def built():
    return build_profile(load_dir(SAMPLES))


def _check_id(profile, text: str) -> str:
    return next(w.id for w in profile.warnings if w.code == CODE and text in w.message)


def test_check_ids_are_stable(built) -> None:
    again = build_profile(load_dir(SAMPLES))
    assert [w.id for w in built.warnings] == [w.id for w in again.warnings]


def test_ask_hardware_team_holds_values_out_of_documents(built) -> None:
    wid = _check_id(built, "no isolator")
    ask = Decision(field_key=CHECK_PREFIX + wid, action="ask", decided_by="t")
    reviewed = apply_decisions(built, [TEMP, ask])
    w = next(w for w in reviewed.warnings if w.id == wid)
    assert w.resolution == "ask"
    assert reviewed.fields["protection.isolation"].value is None

    approved = finalize(reviewed)
    assert "protection.isolation" not in approved.fields
    assert [x.reason for x in approved.left_out] == ["ask"]
    assert "protection.isolation" not in build_facts(approved)

    qs = questions(approved)
    assert len(qs) == 1 and "no isolator" in qs[0].text
    assert qs[0].values[0].value and "2.5" in qs[0].values[0].value


def test_left_out_topic_is_blocked_in_prose(built) -> None:
    rm = Decision(field_key="protection.isolation", action="remove", decided_by="t")
    approved = finalize(apply_decisions(built, [TEMP, rm]))
    facts = build_facts(approved)
    left = {x.key: x.label for x in approved.left_out}
    raw = "- Connecting isolated RS485 devices to a CAN network"
    codes = [i.code for i in check(raw, facts, left_out=left).errors]
    assert codes == ["left_out_claim"]
    codes = [i.code for i in check("Rated {{protection.isolation}}.", facts, left_out=left).errors]
    assert codes == ["left_out_claim"]
    assert not check("- Connecting RS485 devices", facts, left_out=left).errors


def test_confirmed_check_is_marked_ok(built) -> None:
    wid = _check_id(built, "Power does not add up")
    ok = Decision(field_key=CHECK_PREFIX + wid, action="ok", decided_by="t")
    reviewed = apply_decisions(built, [ok])
    assert next(w for w in reviewed.warnings if w.id == wid).resolution == "ok"
    assert reviewed.fields["power.consumption"].value is not None


def test_check_decisions_are_validated(built) -> None:
    with pytest.raises(DecisionError):
        validate_decision(built, Decision(field_key="check:nope", action="ok", decided_by="t"))
    wid = _check_id(built, "no isolator")
    with pytest.raises(DecisionError):
        validate_decision(
            built, Decision(field_key=CHECK_PREFIX + wid, action="edit", decided_by="t")
        )


def test_pin_lists_are_not_values(built) -> None:
    facts = build_facts(finalize(apply_decisions(built, [TEMP])))
    raw = "Connect the bus to J2 pins 1 (RS485_A) and 2 (RS485_B), with pin 3 as reference."
    assert not [i for i in check(raw, facts).issues if i.code == "bare_number"]


def test_decide_once_through_the_api(client, auth, project, settings, session_factory) -> None:
    from tests.test_gate1_api import _extract, _worker
    from tests.test_profile_api import _upload_samples

    pid = project["id"]
    _upload_samples(client, auth, pid)
    worker = _worker(settings, session_factory)
    _extract(client, auth, pid, worker)
    base = f"/api/projects/{pid}/profile/versions/1"
    v = client.get(base, headers=auth).json()
    iso = next(w for w in v["profile"]["warnings"] if "no isolator" in w["message"])
    power = next(w for w in v["profile"]["warnings"] if "Power does not add up" in w["message"])

    r = client.put(f"{base}/decisions/check:{iso['id']}", json={"action": "ask"}, headers=auth)
    assert r.status_code == 200, r.text
    r = client.put(f"{base}/decisions/check:{power['id']}", json={"action": "ok"}, headers=auth)
    assert r.status_code == 200, r.text
    r = client.put(f"{base}/decisions/check:nope", json={"action": "ok"}, headers=auth)
    assert r.status_code == 422
    client.put(f"{base}/decisions/{TEMP.field_key}", json={"action": "accept"}, headers=auth)

    q = client.get(f"/api/projects/{pid}/questions", headers=auth).json()
    assert len(q["questions"]) == 1 and "no isolator" in q["questions"][0]["text"]

    r = client.post(f"{base}/approve", json={}, headers=auth)
    assert r.status_code == 200, r.text
    approved = r.json()["profile"]
    assert "protection.isolation" not in approved["fields"]
    assert approved["left_out"][0]["reason"] == "ask"
    answers = {w["id"]: w["resolution"] for w in approved["warnings"] if w.get("resolution")}
    assert answers == {iso["id"]: "ask", power["id"]: "ok"}
    # The sheet still lists it after approval.
    q = client.get(f"/api/projects/{pid}/questions", headers=auth).json()
    assert len(q["questions"]) == 1
