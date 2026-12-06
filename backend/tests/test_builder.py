import json
from pathlib import Path

from app.eval.score import load_dir, score
from app.profile.builder import agree, build_profile, component_for
from app.profile.schema import FieldStatus, Measure, SourceFileStatus
from tests.test_extractors import SAMPLES, make_input

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "golden" / "rs485-gateway.json"


def test_agree_rules() -> None:
    rng = Measure(min=9, typ=24, max=36, unit="V")
    assert agree(rng, Measure(min=9, max=36, unit="V"))  # partial info, same bounds
    assert agree(Measure(min=1200, max=921600, unit="bps"), Measure(typ=115200, unit="bps"))
    assert not agree(Measure(min=-40, max=85, unit="degC"), Measure(min=-20, max=70, unit="degC"))
    assert not agree(rng, Measure(typ=48, unit="V"))
    assert not agree(rng, Measure(min=9, max=36, unit="A"))
    assert agree("IGW-485C", "igw-485c")
    assert agree("STM32F407", "STM32F407 Cortex-M4")
    assert not agree("1.4.2", "1.5.0")


def test_component_detection() -> None:
    mpns = ["MAX3485ESA+", "STM32F407VGT6", "SMBJ36A"]
    assert component_for(make_input(SAMPLES / "MAX3485.pdf", "datasheet"), mpns) == "MAX3485ESA+"
    product = make_input(SAMPLES / "IGW-485C_Datasheet.pdf", "datasheet")
    assert component_for(product, mpns) is None


def test_sample_profile() -> None:
    profile = build_profile(load_dir(SAMPLES))
    op = profile.fields["environmental.operating_temperature"]
    assert op.status == FieldStatus.CONFLICT
    assert op.observations[0].source.file_name == "electrical_specs.xlsx"  # spec sheet wins
    assert any(o.source.file_name == "README.md" for o in op.observations)
    assert "README.md" in (op.note or "")

    # Component values are namespaced, never mixed into product fields
    assert "component.MAX3485ESA.power.input_voltage" in profile.fields
    assert profile.fields["power.input_voltage"].value == Measure(min=9, typ=24, max=36, unit="V")
    assert not any(p.signal in {"RO", "RE"} for p in profile.pins)

    roles = {f.name: f for f in profile.files}
    assert roles["MAX3485.pdf"].role == "component:MAX3485ESA+"
    assert roles["PCB_top.png"].status == SourceFileStatus.PENDING_AI
    assert profile.stats.files_pending_ai == 1


def test_golden_set_regression_gate() -> None:
    """Extraction quality must not regress on golden set v0."""
    result = score(build_profile(load_dir(SAMPLES)), json.loads(GOLDEN.read_text("utf-8")))
    assert result["errors"] == []
    assert result["numeric_fidelity"] == 1.0
    for area in ("fields", "pins", "bom", "interfaces"):
        assert result[area]["f1"] == 1.0, area


def test_missing_required_fields_and_bad_files(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("# Thing\n\nSupply voltage: 5 V\n", encoding="utf-8")
    (tmp_path / "broken.xlsx").write_bytes(b"not really an xlsx")
    files = [
        make_input(tmp_path / "notes.md", "readme"),
        make_input(tmp_path / "broken.xlsx", "spec_sheet"),
    ]
    profile = build_profile(files)
    assert profile.fields["power.input_voltage"].value == Measure(typ=5, unit="V")
    assert profile.fields["firmware.version"].status == FieldStatus.MISSING
    assert profile.fields["mechanical.dimensions"].status == FieldStatus.MISSING
    assert any(w.code == "unreadable_file" for w in profile.warnings)
    assert profile.stats.fields_missing >= 3


def test_pin_conflicts_are_warned(tmp_path: Path) -> None:
    a = tmp_path / "pinout.csv"
    a.write_text("Connector,Pin,Signal\nJ1,1,VIN\nJ1,2,GND\n", encoding="utf-8")
    b = tmp_path / "README.md"
    b.write_text(
        "| Connector | Pin | Signal |\n|---|---|---|\n| J1 | 1 | +24V |\n", encoding="utf-8"
    )
    profile = build_profile([make_input(a, "pin_mapping"), make_input(b, "readme")])
    assert [p.signal for p in profile.pins if p.pin == "1"] == ["VIN"]  # pin map wins
    assert any(w.code == "pin_conflict" for w in profile.warnings)
