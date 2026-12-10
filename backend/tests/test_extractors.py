import hashlib
import uuid
from pathlib import Path

from openpyxl import Workbook

from app.extractors.base import InputFile
from app.extractors.firmware import extract_firmware
from app.extractors.markdown import extract_markdown
from app.extractors.pdf import extract_pdf
from app.extractors.spreadsheet import extract_spreadsheet
from app.extractors.table_parsers import expand_refs
from app.profile.schema import Measure

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "rs485-gateway"


def make_input(path: Path, kind: str) -> InputFile:
    return InputFile(
        file_id=uuid.uuid4(),
        name=path.name,
        kind=kind,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        path=path,
    )


def fields_by_key(res) -> dict:
    return {f.key: f for f in res.fields}


def test_expand_refs() -> None:
    assert expand_refs("R1-R4") == ["R1", "R2", "R3", "R4"]
    assert expand_refs("R5, R6") == ["R5", "R6"]
    assert expand_refs("C1-6 C9") == ["C1", "C2", "C3", "C4", "C5", "C6", "C9"]
    assert expand_refs("U1;U2") == ["U1", "U2"]


def test_bom_csv(tmp_path: Path) -> None:
    p = tmp_path / "bom.csv"
    p.write_text(
        "Designator;Quantity;Value;Manufacturer Part Number;Populate\n"
        "R1-R3;3;10k;RC0603;yes\n"
        "R9;1;0R;RC0603-0R;no\n"
        "C1, C2;3;100n;GRM188;yes\n"
        "Total;7;;;\n",
        encoding="utf-8",
    )
    res = extract_spreadsheet(make_input(p, "bom"))
    assert [b.refs for b in res.bom] == [["R1", "R2", "R3"], ["R9"], ["C1", "C2"]]
    assert [b.dnp for b in res.bom] == [False, True, False]
    assert res.bom[0].source.locator == "csv;row=2"
    assert [w.code for w in res.warnings] == ["bom_qty_mismatch"]


def test_pin_map_carries_connector_and_splits_j_dot_pin(tmp_path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "IO"
    ws.append(["Pin", "Signal name", "Type"])
    ws.append(["J5.1", "SDA", "I/O"])
    ws.append(["J5.2", "SCL", "I/O"])
    ws.append(["J5.3", "3V3", ""])
    p = tmp_path / "pins.xlsx"
    wb.save(p)
    res = extract_spreadsheet(make_input(p, "pin_mapping"))
    assert [(x.connector, x.pin, x.signal, x.direction) for x in res.pins] == [
        ("J5", "1", "SDA", "bidir"),
        ("J5", "2", "SCL", "bidir"),
        ("J5", "3", "3V3", "power"),
    ]


def test_spec_sheet_sample() -> None:
    res = extract_spreadsheet(make_input(SAMPLES / "electrical_specs.xlsx", "spec_sheet"))
    f = fields_by_key(res)
    assert f["power.input_voltage"].value == Measure(min=9, typ=24, max=36, unit="V")
    assert f["power.input_voltage"].source.locator == "sheet=Electrical;row=2"
    assert f["environmental.operating_temperature"].value == Measure(min=-40, max=85, unit="degC")
    assert f["product.model"].value == "IGW-485C"
    assert f["mechanical.dimensions"].value == "100 × 60 × 25 mm"
    assert f["reliability.mtbf"].label == "MTBF"
    assert f["power.input_current"].conditions == "at 24 V"  # Conditions column kept


def test_firmware_yaml_and_header() -> None:
    y = fields_by_key(extract_firmware(make_input(SAMPLES / "config.yaml", "firmware_config")))
    assert y["firmware.version"].value == "1.4.2"
    assert y["interface.rs485.baud_rate"].value == Measure(typ=115200, unit="bps")
    assert y["firmware.config.watchdog_ms"].value == 2000

    h = fields_by_key(extract_firmware(make_input(SAMPLES / "board_config.h", "firmware_config")))
    assert h["product.revision"].value == "B"
    assert h["interface.can.bitrate"].value == Measure(typ=500000, unit="bps")
    assert h["firmware.config.led_blink_ms"].value == 500
    assert h["firmware.version"].source.locator.startswith("line=")


def test_firmware_json_ini(tmp_path: Path) -> None:
    j = tmp_path / "settings.json"
    j.write_text('{"uart": {"baudRate": 9600}, "fw_version": "2.0.1"}', encoding="utf-8")
    f = fields_by_key(extract_firmware(make_input(j, "firmware_config")))
    assert f["interface.uart.baud_rate"].value == Measure(typ=9600, unit="bps")
    assert f["firmware.version"].value == "2.0.1"

    ini = tmp_path / "device.ini"
    ini.write_text("[can]\nbitrate = 250000\n", encoding="utf-8")
    f = fields_by_key(extract_firmware(make_input(ini, "firmware_config")))
    assert f["interface.can.bitrate"].value == Measure(typ=250000, unit="bps")


def test_bad_config_is_a_warning_not_a_crash(tmp_path: Path) -> None:
    p = tmp_path / "broken.json"
    p.write_text("{not json", encoding="utf-8")
    res = extract_firmware(make_input(p, "firmware_config"))
    assert res.fields == []
    assert res.warnings[0].code == "unreadable_file"


def test_readme() -> None:
    f = fields_by_key(extract_markdown(make_input(SAMPLES / "README.md", "readme")))
    assert f["product.name"].value == "RS485 Industrial Gateway"
    assert f["product.name"].source.confidence < 1
    assert f["environmental.operating_temperature"].value == Measure(min=-20, max=70, unit="degC")
    assert f["interface.usb"].value == "USB-C console"


def test_product_pdf_tables_and_text() -> None:
    res, has_text = extract_pdf(make_input(SAMPLES / "IGW-485C_Datasheet.pdf", "datasheet"))
    assert has_text
    f = fields_by_key(res)
    assert f["power.input_voltage"].value == Measure(min=9, typ=24, max=36, unit="V")
    assert f["power.input_voltage"].source.locator == "page=1;table=1;row=2"
    assert f["protection.isolation"].value == Measure(max=2500, unit="V")
    assert f["power.consumption"].value == Measure(max=2, unit="W")
    assert f["compliance.certifications"].value.startswith("CE")


def test_component_pdf_pin_table_can_be_excluded() -> None:
    file = make_input(SAMPLES / "MAX3485.pdf", "datasheet")
    with_pins, _ = extract_pdf(file)
    without, _ = extract_pdf(file, allow_pins=False)
    assert len(with_pins.pins) == 4
    assert without.pins == []


def test_scanned_pdf_flagged(tmp_path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    p = tmp_path / "scan.pdf"
    doc.save(p)
    res, has_text = extract_pdf(make_input(p, "datasheet"))
    assert not has_text
    assert res.warnings[-1].code == "no_text_layer"
