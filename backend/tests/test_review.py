"""Gate 1 logic, diff and Change Log as pure functions (no DB)."""

import pytest

from app.eval.score import load_dir
from app.profile.builder import build_profile
from app.profile.changelog import ApprovedVersion, build_changelog
from app.profile.diff import diff_profiles
from app.profile.precedence import effective_order, rank, validate_overrides
from app.profile.review import (
    Decision,
    DecisionError,
    apply_decisions,
    carry_forward,
    finalize,
    observation_ref,
    open_items,
    parse_manual,
    validate,
)
from app.profile.schema import FieldStatus, HardwareProfile, Measure, ProfileField
from tests.test_extractors import SAMPLES

TEMP = "environmental.operating_temperature"


@pytest.fixture(scope="module")
def sample() -> HardwareProfile:
    return build_profile(load_dir(SAMPLES))


def dec(key: str, action: str, **kw) -> Decision:
    return Decision(field_key=key, action=action, decided_by="tester", **kw)  # type: ignore[arg-type]


# ------------------------------------------------------------------ decisions


def test_open_items_and_accept(sample: HardwareProfile) -> None:
    assert open_items(sample) == [TEMP]
    reviewed = apply_decisions(sample, [dec(TEMP, "accept")])
    assert reviewed.fields[TEMP].status == FieldStatus.APPROVED
    assert reviewed.fields[TEMP].display == sample.fields[TEMP].display
    assert open_items(reviewed) == []
    assert reviewed.stats.open_items == 0 and reviewed.stats.fields_approved == 1
    # the extracted profile is never modified
    assert sample.fields[TEMP].status == FieldStatus.CONFLICT


def test_choose_other_source(sample: HardwareProfile) -> None:
    readme = next(o for o in sample.fields[TEMP].observations if o.source.file_name == "README.md")
    reviewed = apply_decisions(sample, [dec(TEMP, "choose", choice=observation_ref(readme))])
    f = reviewed.fields[TEMP]
    assert f.status == FieldStatus.APPROVED
    assert f.value == Measure(min=-20, max=70, unit="degC")
    assert f.observations[0].source.file_name == "README.md"
    assert "README.md" in (f.note or "")


def test_choose_unknown_observation_rejected(sample: HardwareProfile) -> None:
    bad = dec(TEMP, "choose", choice={"file_id": None, "locator": "x", "display": "y"})
    with pytest.raises(DecisionError):
        validate(sample, bad)
    # and an invalid stored decision is skipped, leaving the field open
    assert open_items(apply_decisions(sample, [bad])) == [TEMP]


def test_edit_parses_units(sample: HardwareProfile) -> None:
    reviewed = apply_decisions(sample, [dec("power.input_voltage", "edit", input="12000 mV")])
    f = reviewed.fields["power.input_voltage"]
    assert f.status == FieldStatus.EDITED
    assert f.value == Measure(typ=12.0, unit="V")
    assert f.observations[0].source.file_kind == "manual"
    assert f.observations[0].source.file_id is None
    assert f.observations[0].source.raw_text == "12000 mV"


@pytest.mark.parametrize(
    ("key", "text"),
    [
        ("power.input_voltage", "about twelve"),  # no number
        ("power.input_voltage", "500 mA"),  # wrong dimension
        ("power.input_voltage", "  "),
    ],
)
def test_edit_rejects_bad_values(sample: HardwareProfile, key: str, text: str) -> None:
    with pytest.raises(DecisionError):
        parse_manual(key, sample.fields[key], text)


def test_edit_text_field(sample: HardwareProfile) -> None:
    reviewed = apply_decisions(sample, [dec("product.model", "edit", input="IGW-485C-X")])
    assert reviewed.fields["product.model"].value == "IGW-485C-X"


def test_not_applicable_only_for_required(sample: HardwareProfile) -> None:
    missing = sample.model_copy(deep=True)
    missing.fields["mechanical.weight"] = ProfileField(
        key="mechanical.weight",
        label="Weight",
        category="mechanical",
        status=FieldStatus.MISSING,
        required=True,
    )
    with pytest.raises(DecisionError):
        validate(missing, dec("mechanical.weight", "accept"))  # nothing to accept
    reviewed = apply_decisions(missing, [dec("mechanical.weight", "not_applicable")])
    assert reviewed.fields["mechanical.weight"].status == FieldStatus.APPROVED
    assert reviewed.fields["mechanical.weight"].display == "Not applicable"
    with pytest.raises(DecisionError):
        validate(sample, dec("power.input_current", "not_applicable"))


def test_finalize(sample: HardwareProfile) -> None:
    with pytest.raises(DecisionError):
        finalize(sample)
    final = finalize(apply_decisions(sample, [dec(TEMP, "accept")]))
    assert all(f.status == FieldStatus.APPROVED for f in final.fields.values())
    assert final.stats.fields_approved == final.stats.fields_total


def test_carry_forward(sample: HardwareProfile) -> None:
    decisions = [dec(TEMP, "accept"), dec("product.model", "edit", input="X-1")]
    same = sample.model_copy(deep=True)
    carried = carry_forward(sample, decisions, same, old_version=3)
    assert [d.field_key for d in carried] == [TEMP, "product.model"]
    assert all(d.carried_from == 3 for d in carried)

    # A field whose readings changed must be reviewed again
    changed = sample.model_copy(deep=True)
    changed.fields[TEMP].observations[-1].display = "-25 – 70°C"
    assert [d.field_key for d in carry_forward(sample, decisions, changed, 3)] == ["product.model"]


# ------------------------------------------------------------------ precedence


def test_precedence_overrides() -> None:
    assert rank("power", "spec_sheet") < rank("power", "datasheet")
    ov = validate_overrides({"power": ["datasheet"]})
    assert ov["power"][0] == "datasheet" and len(ov["power"]) == 11  # completed
    assert rank("power", "datasheet", ov) < rank("power", "spec_sheet", ov)
    assert rank("power", "manual", ov) == -1  # Gate 1 edits always win
    # "default" applies to categories without their own order, not to firmware
    ov = validate_overrides({"default": ["readme"]})
    assert effective_order("mechanical", ov)[0] == "readme"
    assert effective_order("firmware", ov)[0] == "firmware_config"
    assert validate_overrides({"power": None}) == {}
    with pytest.raises(ValueError):
        validate_overrides({"power": ["nonsense"]})
    with pytest.raises(ValueError):
        validate_overrides({"nope": ["bom"]})


def test_precedence_changes_winner() -> None:
    files = load_dir(SAMPLES)
    readme_first = {"environmental": ["readme"]}
    p = build_profile(files, precedence=readme_first)
    assert p.fields[TEMP].observations[0].source.file_name == "README.md"
    assert p.fields[TEMP].value == Measure(min=-20, max=70, unit="degC")
    assert p.fields[TEMP].status == FieldStatus.CONFLICT  # still flagged


# ------------------------------------------------------------------ diff and change log


def _modified(sample: HardwareProfile) -> HardwareProfile:
    new = apply_decisions(sample, [dec("power.input_voltage", "edit", input="9-48 V")])
    new.fields.pop("product.model")
    new.pins[0].signal = "VIN_24V"
    new.pins.pop()
    for b in new.bom:
        if "U2" in b.refs:
            b.mpn = "MAX3485EESA+"
        if "R7" in b.refs:
            b.dnp = False
    new.interfaces = new.interfaces[:-1]
    return new


def test_diff(sample: HardwareProfile) -> None:
    assert diff_profiles(sample, sample).empty
    d = diff_profiles(sample, _modified(sample))
    by_key = {c.key: c for c in d.fields}
    assert by_key["power.input_voltage"].kind == "changed"
    assert by_key["power.input_voltage"].after == "9 – 48 V"
    assert by_key["product.model"].kind == "removed"
    assert {(c.kind, c.connector, c.pin) for c in d.pins} >= {("changed", "J1", "1")}
    assert any(c.kind == "removed" for c in d.pins)
    bom = {tuple(c.refs): c for c in d.bom}
    assert "MAX3485EESA+" in (bom[("U2",)].after or "")
    assert "(DNP)" in (bom[("R7",)].before or "") and "(DNP)" not in (bom[("R7",)].after or "")
    assert len(d.interfaces) == 1 and d.interfaces[0].kind == "removed"


def test_diff_ignores_equal_measures_in_other_units(sample: HardwareProfile) -> None:
    a = apply_decisions(sample, [dec("power.input_voltage", "edit", input="12 V")])
    b = apply_decisions(sample, [dec("power.input_voltage", "edit", input="12000 mV")])
    assert diff_profiles(a, b).empty


def test_changelog(sample: HardwareProfile) -> None:
    v1 = ApprovedVersion(version=1, profile=sample, approved_by="tester")
    v3 = ApprovedVersion(version=3, profile=_modified(sample), approved_by="tester", note="Rev C")
    log = build_changelog("IGW-485C", [v3, v1])
    assert [e.version for e in log.entries] == [3, 1]
    assert log.entries[1].initial and "Initial approved profile" in log.entries[1].summary
    assert log.entries[0].previous_version == 1
    md = log.markdown
    assert md.startswith("# IGW-485C — Change Log")
    assert "## Profile v3" in md and "> Rev C" in md
    assert "- **Input voltage**: 9 – 36 (typ 24) V → 9 – 48 V" in md
    assert "### Bill of materials" in md and "### Pins" in md
    assert "nothing here is written by an AI" in md

    # Deterministic: same input, same output
    assert build_changelog("IGW-485C", [v1, v3]).markdown == md


def test_changelog_unreleased(sample: HardwareProfile) -> None:
    v1 = ApprovedVersion(version=1, profile=sample)
    draft = ApprovedVersion(version=2, profile=_modified(sample))
    log = build_changelog("X", [v1], draft)
    assert log.entries[0].unreleased and log.entries[0].version == 2
    assert "## Unreleased (draft profile v2)" in log.markdown
    assert build_changelog("X", []).entries == []
    assert "No approved profile versions yet" in build_changelog("X", []).markdown
