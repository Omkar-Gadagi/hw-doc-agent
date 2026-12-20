"""Phase 2 boundary cases using independently specified synthetic expectations."""

import hashlib
import uuid
from datetime import UTC, datetime

import pymupdf
import pytest
from docx import Document
from openpyxl import Workbook

from app.extractors.base import InputFile
from app.extractors.classification import classify_content
from app.extractors.pdf_layout import classify_pdf_pages
from app.extractors.wordhtml import extract_document
from app.profile.builder import build_profile
from app.profile.conditions import parse_conditions
from app.profile.provenance import normalize_locator
from app.profile.reading import read_value
from app.profile.schema import HardwareProfile, SourceFileStatus
from app.vision.reader import read_pages


def input_file(path, kind="spec_sheet", origin="filename"):
    return InputFile(
        uuid.uuid4(), path.name, kind, hashlib.sha256(path.read_bytes()).hexdigest(), path, origin
    )


def test_content_classification_and_override(tmp_path):
    path = tmp_path / "Book1.xlsx"
    workbook = Workbook()
    workbook.active.append(["Reference", "MPN", "Quantity"])
    workbook.active.append(["U1", "STM32F407", 1])
    workbook.save(path)
    assert classify_content(path, "spec_sheet", "filename").kind == "bom"
    assert classify_content(path, "other", "manual").kind == "other"
    assert classify_content(path, "other", "legacy").kind == "other"
    profile = build_profile([input_file(path)])
    assert profile.files[0].classification_origin == "content"
    assert len(profile.bom) == 1


def test_missing_formula_cache_and_hidden_sheet(tmp_path):
    path = tmp_path / "spec.xlsx"
    book = Workbook()
    book.active.append(["Parameter", "Value", "Unit"])
    book.active.append(["Input voltage", "=12*2", "V"])
    book.create_sheet("Hidden").sheet_state = "hidden"
    book.save(path)
    profile = build_profile([input_file(path)])
    assert {"formula_without_cache", "hidden_sheet"} <= {w.code for w in profile.warnings}
    assert profile.fields["power.input_voltage"].value is None


def test_requirement_provenance_and_history(tmp_path):
    path = tmp_path / "requirements.docx"
    doc = Document()
    doc.add_heading("Revision history", level=1)
    doc.add_paragraph("Input voltage: 99 V")
    doc.add_heading("Electrical Requirements", level=1)
    doc.add_paragraph("HRS-PWR-001: The unit shall operate from 18 V to 36 V DC.")
    doc.save(path)
    result = extract_document(input_file(path))
    field = next(f for f in result.fields if f.key == "power.input_voltage")
    assert field.value.min == 18 and field.value.max == 36
    assert field.source.requirement_id == "HRS-PWR-001"
    assert field.source.section == "Electrical Requirements"
    assert "paragraph=" in field.source.locator
    assert all("99" not in f.source.raw_text for f in result.fields)


def test_mixed_pdf_page_coverage_and_limit(tmp_path):
    path = tmp_path / "mixed.pdf"
    image = pymupdf.open()
    image.new_page().insert_text((40, 50), "Input current: 150 mA")
    png = image[0].get_pixmap().tobytes("png")
    doc = pymupdf.open()
    doc.new_page().insert_text((40, 50), "Product name: Example Controller")
    for _ in range(7):
        page = doc.new_page()
        page.insert_image(page.rect, stream=png)
    doc.new_page()  # Blank page is explicitly accounted for.
    doc.save(path)
    coverage = classify_pdf_pages(path)
    assert len(coverage) == 9 and coverage[-1]["kind"] == "blank"
    calls = []
    pages = read_pages(
        path, lambda prompt, png: calls.append(prompt) or "Input current: 150 mA", max_pages=2
    )
    assert [p.page for p in pages] == [2, 3]
    assert len(calls) == 2
    assert classify_pdf_pages(path, max_pages=1)[1]["reason"] == "page_limit"
    profile = build_profile([input_file(path)])
    assert len(profile.files[0].pages) == 9
    assert profile.files[0].status == SourceFileStatus.PENDING_AI


@pytest.mark.parametrize(
    "text,dimension,expected",
    [
        ("24 V ±10%", "voltage", (21.6, 24, 26.4)),
        ("9-36 VDC", "voltage", (9, None, 36)),
        ("-40 to +85 °C", "temperature", (-40, None, 85)),
        ("0.25 A", "current", (None, 0.25, None)),
    ],
)
def test_measurement_roles(text, dimension, expected):
    measure = read_value(text, dimension=dimension).measure
    assert measure is not None
    for actual, target in zip((measure.min, measure.typ, measure.max), expected, strict=True):
        assert actual is None if target is None else actual == pytest.approx(target)


@pytest.mark.parametrize("text", ["5 A continuous, 10 A peak", "12 V or 24 V", "IEC 61000-4-2"])
def test_ambiguous_values_are_not_flattened(text):
    assert read_value(text, dimension="voltage" if "V" in text else "current").measure is None


def test_conditions_and_locator():
    assert parse_conditions("100 mA @ 24 V").test_condition == "24 V"
    assert parse_conditions("2.5 kVrms for 60 s").duration == "60 s"
    assert parse_conditions("24 VAC").current_type == "AC"
    assert normalize_locator("page=3;table=2;row=7") == {"page": 3, "table": 2, "row": 7}


def test_legacy_profile_remains_readable():
    profile = HardwareProfile.model_validate(
        {"schema_version": "1.3", "generated_at": datetime.now(UTC)}
    )
    assert profile.schema_version == "1.3"


def test_unreadable_source_is_accounted_for(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not a PDF")
    profile = build_profile([input_file(path)])
    assert len(profile.files) == 1
    assert profile.files[0].status == SourceFileStatus.FAILED


def test_file_classification_origin_api(client, auth, project):
    response = client.post(
        f"/api/projects/{project['id']}/files",
        headers=auth,
        files=[("files", ("settings.ini", b"[serial]\nbaud=9600"))],
    )
    row = response.json()["uploaded"][0]
    assert row["classification_origin"] == "filename"
    changed = client.patch(f"/api/files/{row['id']}", json={"kind": "other"}, headers=auth)
    assert changed.json()["classification_origin"] == "manual"


def test_merged_headers_preserve_source_rows(tmp_path):
    path = tmp_path / "merged.xlsx"
    book = Workbook()
    ws = book.active
    ws.title = "Ratings"
    ws.append(["Parameter", "Limits", None, "Unit"])
    ws.append([None, "Min", "Max", None])
    ws.append(["Input voltage", 9, 36, "V"])
    ws.merge_cells("A1:A2")
    ws.merge_cells("D1:D2")
    book.save(path)
    profile = build_profile([input_file(path)])
    field = profile.fields["power.input_voltage"]
    assert field.value.min == 9 and field.value.max == 36
    source = field.observations[0].source
    assert source.coordinates["row"] == 3
    assert source.coordinates["cells"] == "A3:D3"


def test_missing_source_is_not_silently_omitted(tmp_path):
    path = tmp_path / "missing.png"
    file = InputFile(uuid.uuid4(), path.name, "pcb_image", "missing", path)
    profile = build_profile([file])
    assert len(profile.files) == 1 and profile.files[0].status == SourceFileStatus.FAILED


def test_conditional_requirements_do_not_become_ratings(tmp_path):
    path = tmp_path / "requirements.docx"
    doc = Document()
    doc.add_paragraph("Document revision: 2.1")
    doc.add_heading("Future requirements", level=1)
    doc.add_paragraph("Input voltage: 48 V")
    doc.add_heading("Electrical", level=1)
    doc.add_paragraph("Input voltage: 24 V")
    doc.save(path)
    result = extract_document(input_file(path))
    field = next(f for f in result.fields if f.key == "power.input_voltage")
    assert field.value.typ == 24
    assert field.source.source_revision == "2.1"


def test_mixed_pdf_transcript_merges_and_keeps_page_evidence(tmp_path):
    from app.vision.schema import PageText, VisionAnalysis

    path = tmp_path / "mixed.pdf"
    source = pymupdf.open()
    source.new_page().insert_text((40, 50), "Input current: 100 mA")
    png = source[0].get_pixmap().tobytes("png")
    doc = pymupdf.open()
    doc.new_page().insert_text((40, 50), "Product name: Example Controller")
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    doc.save(path)
    file = input_file(path)
    analysis = VisionAnalysis(
        file_id=file.file_id,
        sha256=file.sha256,
        model="fake",
        prompt_version="test",
        type="pages",
        pages=[PageText(page=2, text="Input current: 100 mA")],
    )
    profile = build_profile([file], vision={str(file.file_id): analysis})
    assert profile.fields["power.input_current"].value.typ == pytest.approx(0.1)
    assert profile.files[0].pages[1]["status"] == "ai_read"
    assert profile.fields["power.input_current"].observations[0].source.coordinates["page"] == 2


def test_non_voltage_operating_sentence_is_not_supply(tmp_path):
    from app.extractors.base import ExtractionResult
    from app.extractors.sentences import extract_sentences

    path = tmp_path / "readme.txt"
    path.write_text("The unit shall operate from 0 to 70 °C.")
    result = ExtractionResult()
    extract_sentences(input_file(path), path.read_text(), result, "line=1")
    assert not any(f.key == "power.input_voltage" for f in result.fields)


def test_manual_edit_updates_measurement_context(tmp_path):
    from app.profile.review import Decision, apply_decisions

    path = tmp_path / "spec.csv"
    path.write_text("Parameter,Value\nInput voltage,24 VAC\n")
    profile = build_profile([input_file(path)])
    assert profile.fields["power.input_voltage"].measurement_condition.current_type == "AC"
    reviewed = apply_decisions(
        profile,
        [
            Decision(
                field_key="power.input_voltage",
                action="edit",
                input="12 VDC",
                decided_by="engineer",
            )
        ],
    )
    field = reviewed.fields["power.input_voltage"]
    assert field.measurement_condition.current_type == "DC"
    assert "AC" not in (field.conditions or "")
