"""Accuracy safeguards on the sample board: engineering cross-checks, conditions kept
with their values, firmware defaults kept apart from rated ranges, unsupported claims."""

import pytest

from app.docs.facts import build_facts, prose_measure
from app.docs.generator import evidence_text
from app.docs.slots import check, render
from app.docs.tables import TABLES, setting_label
from app.eval.score import load_dir
from app.profile.builder import build_profile
from app.profile.checks import CODE, engineering_checks, tvs_standoff
from app.profile.review import Decision, apply_decisions, finalize
from app.profile.schema import BomLine, HardwareProfile, Measure, Provenance
from tests.test_extractors import SAMPLES


@pytest.fixture(scope="module")
def profile() -> HardwareProfile:
    built = build_profile(load_dir(SAMPLES))
    d = Decision(field_key="environmental.operating_temperature", action="accept", decided_by="t")
    return finalize(apply_decisions(built, [d]))


@pytest.fixture(scope="module")
def facts(profile):
    return build_facts(profile)


def _checks(profile: HardwareProfile) -> str:
    return "\n".join(w.message for w in profile.warnings if w.code == CODE)


# --- engineering checks ---------------------------------------------------------------


def test_sample_board_problems_are_flagged(profile) -> None:
    text = _checks(profile)
    assert "Power does not add up" in text and "3.84 W" in text
    assert "SMBJ36A" in text and "no margin" in text
    assert "no isolator" in text and "GND_ISO" in text


def test_checks_follow_gate1_edits(profile) -> None:
    built = build_profile(load_dir(SAMPLES))
    d = Decision(field_key="power.consumption", action="edit", input="4 W", decided_by="t")
    edited = apply_decisions(built, [d])
    assert "Power does not add up" not in _checks(edited)


def test_tvs_standoff_by_family() -> None:
    def line(mpn: str) -> BomLine:
        src = Provenance(file_name="bom.csv", file_kind="bom", locator="row=1", raw_text=mpn)
        return BomLine(refs=["D1"], quantity=1, mpn=mpn, source=src)

    assert tvs_standoff(line("SMBJ36A")) == 36
    assert tvs_standoff(line("P6KE47A")) == pytest.approx(40.2)
    assert tvs_standoff(line("LM317")) is None


def test_no_false_alarms_on_a_consistent_profile(profile) -> None:
    ok = profile.model_copy(deep=True)
    ok.fields["power.consumption"].value = Measure(max=4, unit="W")
    ok.fields["power.input_voltage"].value = Measure(min=9, typ=24, max=30, unit="V")
    ok.fields.pop("protection.isolation")
    ok.pins = [p for p in ok.pins if "ISO" not in p.signal and p.signal != "VIN"]
    assert engineering_checks(ok) == []


# --- what the documents say -----------------------------------------------------------


def test_prose_measures_read_naturally() -> None:
    assert (
        prose_measure(Measure(typ=85e-3, max=160e-3, unit="A")) == "85 mA typical, 160 mA maximum"
    )
    assert prose_measure(Measure(max=2, unit="W")) == "2 W maximum"
    assert prose_measure(Measure(min=-40, max=85, unit="degC")) == "-40 °C to 85 °C"


def test_no_doubled_max_and_conditions_kept(facts) -> None:
    out = render("It draws a maximum of {{power.consumption}}. ESD: {{protection.esd}}.", facts)
    assert "maximum of 2 W." in out and "maximum maximum" not in out
    assert "RS485 line" in out  # the source's condition, never widened to the whole unit


def test_conditions_are_printed_once(facts) -> None:
    out = render("{{protection.esd}} and again {{protection.esd}}", facts)
    cond = facts["protection.esd"].conditions
    assert cond and out.lower().count(cond.lower()) == 1
    # A property of the unit is not printed as a condition of the value.
    assert "reverse-polarity" not in render("{{power.input_voltage}}", facts)


def test_default_settings_never_show_a_range_as_default(profile) -> None:
    table = TABLES["settings"](profile)
    row = next(r for r in table.splitlines() if r.startswith("| RS485 baud rate"))
    assert row.split("|")[2].strip() == "115.2 kbps"
    assert "921.6" in row.split("|")[3]
    assert "`" not in table  # no raw firmware keys
    assert setting_label("rs485_modbus_address") == "RS485 Modbus address"
    assert setting_label("watchdog_ms") == "Watchdog (ms)"


def test_datasheet_keeps_every_approved_value(profile) -> None:
    assert "MTBF" in TABLES["ratings_environmental"](profile)
    assert "Conditions" in TABLES["ratings_electrical"](profile)


def test_on_board_termination_is_a_fact(facts) -> None:
    assert "R5, R6" in facts["board.termination"].display
    assert "CAN/RS485" in facts["board.termination"].display


def test_unsupported_claims_are_caught(profile, facts) -> None:
    ev = evidence_text(profile, facts, [])
    res = check(
        "Mount it with the provided mounting brackets. Has surge protection.", facts, (), ev
    )
    msg = " ".join(i.message for i in res.issues if i.code == "unsupported_claim")
    assert "brackets" in msg and "surge" in msg
    clean = check("Supports CAN FD on {{connectors.list}}.", facts, (), ev)
    assert not [i for i in clean.issues if i.code == "unsupported_claim"]


def test_standard_names_are_not_bare_numbers(facts) -> None:
    res = check("ESD tested to IEC 61000-4-2 on {{connectors.list}}.", facts)
    assert not [i for i in res.issues if i.code == "bare_number"]


def test_termination_fact_reads_naturally(facts) -> None:
    assert facts["board.termination"].display.startswith("120 Ω termination resistors")


def test_invented_group_key_points_to_the_real_keys(facts) -> None:
    # The Kaggle run wrote this; the retry message must say how to fix it.
    raw = "- Supporting {{interface.rs485}} signals for industrial installations"
    issues = [i for i in check(raw, facts).issues if i.code == "unknown_key"]
    assert len(issues) == 1
    msg = issues[0].message
    assert "{{interface.rs485.baud_rate}}" in msg
    assert "plain text" in msg


def test_misspelled_key_gets_a_suggestion(facts) -> None:
    raw = "Runs from {{power.input_voltag}}."
    msg = next(i.message for i in check(raw, facts).issues if i.code == "unknown_key")
    assert "Did you mean {{power.input_voltage}}" in msg
