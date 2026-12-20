"""Files written to somebody else's template: other words, other layouts, Word and HTML,
Gerbers. The rule everywhere: a value is read right, or kept in words, or reported as not
read. Never a wrong number, never a silent loss."""

import zipfile
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from openpyxl import Workbook

from app.docs.tables import TABLES
from app.eval.score import load_dir
from app.profile.builder import build_profile
from app.profile.catalog import match_label
from app.profile.reading import read_value
from tests.test_extractors import SAMPLES, make_input


@pytest.mark.parametrize(
    ("text", "dimension", "expected"),
    [
        ("1,200 mA", "current", (None, 1.2, None, "A")),
        ("-40˚C to +85˚C", "temperature", (-40, None, 85, "°C")),
        ("minus 40 to plus 85 deg C", "temperature", (-40, None, 85, "°C")),
        ("(−20…+60) °C", "temperature", (-20, None, 60, "°C")),
        ("18V~60V DC", "voltage", (18, None, 60, "V")),
        ("24 VDC ±10%", "voltage", (None, 24, None, "V")),
        ("max. 60 V", "voltage", (None, None, 60, "V")),
    ],
)
def test_the_same_value_written_differently(text, dimension, expected) -> None:
    m = read_value(text, dimension=dimension).measure
    assert m is not None
    scale = 1000 if m.unit == "mA" else 1
    got = [None if x is None else x / scale for x in (m.min, m.typ, m.max)]
    assert got == [None if x is None else pytest.approx(x) for x in expected[:3]]


@pytest.mark.parametrize(
    "text", ["5 A continuous, 10 A peak", "12/24 V", "±8 kV contact, ±15 kV air", "IEC 60068-2-1"]
)
def test_two_meanings_stay_in_words(text) -> None:
    assert read_value(text).measure is None


@pytest.mark.parametrize("text", ["230 VAC", "230 V AC", "230 V~", "230 V a.c.", "230V (AC)"])
def test_ac_is_never_dropped(text) -> None:
    r = read_value(text, dimension="voltage")
    assert r.measure is not None and r.measure.typ == 230 and "AC" in (r.note or "")


def test_labels() -> None:
    def key(label: str) -> str | None:
        fd = match_label(label)
        return fd.key if fd else None

    assert key("Working temperature range") == "environmental.operating_temperature"
    assert key("Degree of protection") == "environmental.ip_rating"
    # Something else's supply, not the product's input
    assert key("Supply voltage for sensors") is None


@pytest.fixture(scope="module")
def bmu():
    return build_profile(load_dir(Path(SAMPLES).parent / "company-style-bmu"))


def test_company_style_values(bmu) -> None:
    shown = {k: f.display for k, f in bmu.fields.items()}
    expected = {
        "product.model": "BMU-200",
        "product.revision": "B2",  # not the document's own revision 1.3
        "firmware.version": "3.4.0",
        "power.input_voltage": "18 – 60 (typ 48) V",  # not 9-60 V of the revision history
        "power.input_current": "max 1.2 A",
        "power.consumption": "max 25 W",
        "environmental.humidity": "10 – 90 %RH",
        "mechanical.dimensions": "145 × 90 × 40 mm",  # not the bare board's size
        "mechanical.weight": "350 g",
        "pcb.size": "140 × 85 mm",
        "spec.node_address": "16",  # tracked change: 7 deleted, 16 inserted
    }
    assert {k: shown.get(k) for k in expected} == expected
    assert bmu.fields["environmental.humidity"].conditions == "non-condensing"
    temp = bmu.fields["environmental.operating_temperature"].value
    assert (temp.min, temp.max) == (-30, 70)
    assert not [f.key for f in bmu.fields.values() if f.status.value in ("conflict", "missing")]
    assert bmu.warnings == []


def test_company_style_tables(bmu) -> None:
    assert [(p.connector, p.pin, p.signal) for p in bmu.pins][:3] == [
        ("J1", "1", "VBAT+"),
        ("J1", "2", "VBAT-"),
        ("J2", "1", "CAN_H"),
    ]
    assert len(bmu.pins) == 9
    refs = {tuple(b.refs) for b in bmu.bom}
    assert ("C1", "C2", "C3", "C4", "C7") in refs and ("K1", "K2") in refs
    assert len(bmu.bom) == 6  # the TOTAL row is not a part
    assert "| W1 | Battery + | J1-1 (VBAT+) | Red | 1.5 |" in TABLES["wiring_list"](bmu)
    assert "| Over-temperature limit | 60°C | 40 - 80 °C |" in TABLES["settings"](bmu)


def _docx(path: Path, *tables, lines=()) -> None:
    d = Document()
    for text in lines:
        d.add_paragraph(text)
    for title, rows in tables:
        d.add_paragraph(title)
        t = d.add_table(0, len(rows[0]))
        for r in rows:
            for c, x in zip(t.add_row().cells, r, strict=True):
                c.text = x
    d.save(path)


def test_word_with_other_headings(tmp_path: Path) -> None:
    _docx(
        tmp_path / "System spec.docx",
        ("Ratings", [
            ("Characteristic", "Symbol", "Min.", "Nom.", "Max.", "Units"),
            ("Supply voltage", "Vs", "85", "230", "265", "V AC"),
            ("Ambient temperature", "Ta", "-20", "25", "+60", "deg C"),
        ]),
        ("Terminal block X2", [("Terminal", "Marking", "Use"), ("1", "A", "RS485 A"),
                               ("2", "B", "RS485 B"), ("3", "GND", "RS485 ground")]),
        lines=["Weight - approx. 0.4 kg", "Enclosure size – 120 mm (W) x 80 mm (H) x 55 mm (D)"],
    )  # fmt: skip
    p = build_profile(load_dir(tmp_path))
    f = p.fields
    assert f["power.input_voltage"].display == "85 – 265 (typ 230) V"
    assert f["power.input_voltage"].conditions == "AC"  # dropping this would be dangerous
    assert f["mechanical.weight"].display == "400 g"
    assert f["mechanical.dimensions"].display == "120 × 80 × 55 mm"
    assert [x.connector for x in p.pins] == ["X2"] * 3
    assert [(i.type, i.connector) for i in p.interfaces] == [("RS485", "X2")]


def test_pdf_columns_without_lines(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    rows = [("Input voltage", "85 - 265 VAC"), ("Storage temperature", "-40 to +85 °C")]
    for i, (a, b) in enumerate(rows):
        page.insert_text((60, 80 + i * 18), a, fontsize=10)
        page.insert_text((260, 80 + i * 18), b, fontsize=10)
    page.insert_text((60, 200), "The unit shall have an operating temperature of -10 to 50 °C.")
    pdf.save(tmp_path / "functional.pdf")
    f = build_profile(load_dir(tmp_path)).fields
    assert f["environmental.storage_temperature"].value.min == -40  # the minus is a sign
    assert f["power.input_voltage"].value.max == 265
    # Stated only in a sentence: a suggestion to confirm, not a fact
    assert f["environmental.operating_temperature"].status.value == "ai_suggested"
    assert f["environmental.operating_temperature"].value.min == -10


def test_several_tables_on_one_sheet(tmp_path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    for r in [
        ["Cable connections"], ["Cable ID", "Origin", "Destination"], ["C1", "Breaker", "X1-1"], [],
        ["Lamps"], ["Indicator", "Status", "Indicates"], ["COMM", "Flashing", "Bus traffic"],
    ]:  # fmt: skip
        ws.append(r)
    wb.save(tmp_path / "setup.xlsx")
    p = build_profile(load_dir(tmp_path))
    assert p.tables[0].rows == [["C1", "Breaker", "X1-1"]]
    assert p.fields["spec.comm_led"].display == "Flashing: Bus traffic"


def test_nothing_is_lost_silently(tmp_path: Path) -> None:
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0")
    _docx(
        tmp_path / "odd.docx",
        ("Odd", [("Foo", "Bar", "Baz"), ("a", "b", "c"), ("d", "e", "f")]),
    )
    with zipfile.ZipFile(tmp_path / "photos.zip", "w") as z:
        z.writestr("a.jpg", b"x")
    codes = {(w.file_name, w.code) for w in build_profile(load_dir(tmp_path)).warnings}
    assert ("old.doc", "file_not_read") in codes
    assert ("photos.zip", "file_not_read") in codes
    assert ("odd.docx", "unrecognized_table") in codes


def test_gerber_set() -> None:
    from app.extractors.gerber import extract_gerber

    path = next((Path(SAMPLES).parent / "company-style-bmu").glob("*.zip"))
    res, summary = extract_gerber(make_input(path, "gerber"))
    assert {f.key: f.display for f in res.fields} == {
        "pcb.size": "140 × 85 mm",
        "pcb.layers": "4 layers",
    }
    assert "4 copper, 1 drill" in summary


def test_bad_zip_is_reported(tmp_path: Path) -> None:
    from app.extractors.gerber import extract_gerber

    bad = tmp_path / "x.zip"
    bad.write_bytes(b"not a zip")
    res, _ = extract_gerber(make_input(bad, "gerber"))
    assert [w.code for w in res.warnings] == ["unreadable_file"]


def test_heading_over_two_rows(tmp_path: Path) -> None:
    _docx(
        tmp_path / "HW spec.docx",
        ("Specs", [
            ("Sr. No.", "Particulars", "Specification", "", ""),
            ("", "", "Min", "Typ", "Max"),
            ("1", "Input Voltage (VDC)", "20", "24", "28"),
            ("2", "Operating Temp (°C)", "0", "25", "55"),
        ]),
        ("Summary", [("Sl No", "Item", "Description"), ("1", "Input supply", "24V DC, +/-15%"),
                     ("2", "Weight", "750 grams")]),
        lines=["Note: Do not exceed 28 V at the input."],
    )  # fmt: skip
    f = build_profile(load_dir(tmp_path)).fields
    t = f["environmental.operating_temperature"].value
    assert (t.min, t.typ, t.max) == (0, 25, 55)
    assert f["power.input_voltage"].display == "20 – 28 (typ 24) V"
    assert f["power.input_voltage"].conditions is None  # ±15% was said about 24 V
    assert "spec.note" not in f


def test_columns_without_heading_stay_in_words(tmp_path: Path) -> None:
    rows = [("Parameter", "Value", "", ""), ("Operating temperature", "0", "25", "55")]
    _docx(tmp_path / "HW spec.docx", ("Specs", rows))
    f = build_profile(load_dir(tmp_path)).fields
    assert f["environmental.operating_temperature"].value == "0 / 25 / 55"


def test_unreadable_parts_are_reported(tmp_path: Path) -> None:
    px = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 300), False)
    px.clear_with(200)
    px.save(tmp_path / "pic.png")
    d = Document()
    d.add_paragraph("Weight: 750 g")
    d.add_picture(str(tmp_path / "pic.png"))
    d.save(tmp_path / "wiring.docx")
    (tmp_path / "pic.png").unlink()
    pdf = pymupdf.open()
    pdf.new_page().insert_text((50, 50), "Weight: 750 g")
    pdf.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x")
    (tmp_path / "broken.docx").write_bytes(b"nope")
    codes = {(w.file_name, w.code) for w in build_profile(load_dir(tmp_path)).warnings}
    assert ("wiring.docx", "pictures_not_read") in codes
    assert ("locked.pdf", "unreadable_file") in codes
    assert ("broken.docx", "unreadable_file") in codes


def test_firmware_version_in_a_sentence(tmp_path: Path) -> None:
    _docx(tmp_path / "FW.docx", lines=["Firmware version V1.2.0 runs on the controller."])
    f = build_profile(load_dir(tmp_path)).fields["firmware.version"]
    assert (f.display, f.status.value) == ("V1.2.0", "ai_suggested")
