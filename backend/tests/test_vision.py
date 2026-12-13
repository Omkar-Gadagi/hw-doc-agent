"""Phase 5 vision logic without a model: parsing replies, boxes, part matching, and how
image readings become suggestions, conflicts and checks in the profile."""

import uuid
from pathlib import Path

import pymupdf
import pytest

from app.eval.score import load_dir
from app.extractors.base import InputFile
from app.profile.builder import build_profile
from app.profile.schema import FieldStatus, Method, SourceFileStatus
from app.vision.findings import box_fraction, ref_of, same_part
from app.vision.reader import (
    MAX_SIDE,
    VisionParseError,
    has_text_layer,
    image_png,
    parse_reading,
    read_image,
    read_pages,
)
from app.vision.schema import PageText, VisionAnalysis, VisionReading
from tests.test_extractors import SAMPLES

BOARD = {
    "summary": "Top view of a green PCB",
    "connectors": [
        {"label": "J1", "type": "terminal block", "box": [90, 135, 140, 225]},
        {"label": "J2"},
        {"label": "J3"},
        {"label": "J4 USB-C", "box": [1068, 330, 1155, 392]},
        {"label": "J5 SWD", "box": [890, 650, 990, 670]},
    ],
    "components": [
        {"ref": "U1", "marking": "STM32F407VGT6"},
        {"ref": "U2", "marking": "MAX3485"},
        {"ref": "U3", "marking": "TJA1051T", "box": [300, 555, 420, 615]},
        {"ref": "U4", "marking": "LMR36015"},
    ],
    "leds": [
        {"label": "PWR", "color": "green"},
        {"label": "RUN", "color": "blue"},
        {"label": "ERR", "color": "red"},
    ],
    "buttons": [{"label": "RESET"}],
    "markings": [{"text": "IGW-485C  REV B  (c) 2026", "box": [750, 680, 1015, 700]}],
}


@pytest.fixture(scope="module")
def files() -> list[InputFile]:
    return load_dir(SAMPLES)


def _board(files: list[InputFile], reading: dict | None = None, **over) -> VisionAnalysis:
    img = next(f for f in files if f.name == "PCB_top.png")
    data = {
        "file_id": img.file_id,
        "sha256": img.sha256,
        "model": "fake-vl",
        "prompt_version": "1",
        "type": "image",
        "width": 1200,
        "height": 750,
        "reading": VisionReading.model_validate(reading or BOARD),
    }
    return VisionAnalysis(**(data | over))


# --- parsing the model reply --------------------------------------------------------------


def test_parse_reading_tolerates_fences_and_chatter() -> None:
    r = parse_reading(
        'Sure! ```json\n{"connectors": [{"label": "J1", "box": [1, 2, 3, "4"]}]}\n```'
    )
    assert r.connectors[0].label == "J1" and r.connectors[0].box == [1, 2, 3, 4]


def test_parse_reading_drops_unusable_parts() -> None:
    r = parse_reading('{"leds": "none", "buttons": [{"label": "X", "box": [1, 2]}, 5], "extra": 1}')
    assert r.leds == [] and r.buttons[0].box is None and len(r.buttons) == 1


@pytest.mark.parametrize("text", ["no json here", "{not: valid}", "[1, 2]"])
def test_parse_reading_rejects(text: str) -> None:
    with pytest.raises(VisionParseError):
        parse_reading(text)


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ([120, 75, 240, 150], [0.1, 0.1, 0.2, 0.2]),  # pixels
        ([0.1, 0.1, 0.2, 0.2], [0.1, 0.1, 0.2, 0.2]),  # fractions
        ([100, 100, 200, 900], [0.1, 0.1, 0.2, 0.9]),  # 0-1000 (y beyond pixel height)
        ([240, 150, 120, 75], [0.1, 0.1, 0.2, 0.2]),  # corners swapped
        ([5, 5, 5, 5], None),  # empty
        (None, None),
    ],
)
def test_box_fraction(box, expected) -> None:
    assert box_fraction(box, 1200, 750) == expected


def test_refs_and_part_matching() -> None:
    from app.profile.schema import BomLine, Provenance

    src = Provenance(file_name="b", file_kind="bom", locator="r", raw_text="")
    line = BomLine(refs=["U2"], quantity=1, value="MAX3485ESA+", mpn="MAX3485ESA+", source=src)
    assert ref_of("J4 USB-C") == "J4" and ref_of("connector") is None
    assert same_part("MAX3485", line) and same_part("max3485esa", line)
    assert not same_part("TJA1051T", line)
    assert same_part("", line)  # nothing legible: no claim
    assert same_part("MAX3485E 2134", line)  # date / lot code after the part number
    phy = BomLine(refs=["U2"], quantity=1, value="KSZ8081RNACA", mpn="KSZ8081RNACA", source=src)
    assert same_part("KSZ8081RNA", phy) and not same_part("KSZ8081RNB", phy)  # other grade


# --- image -> profile --------------------------------------------------------------------


def test_board_readings_become_suggestions_and_checks(files) -> None:
    a = _board(files)
    p = build_profile(files, vision={str(a.file_id): a})

    leds = p.fields["ui.leds"]
    assert (
        leds.status == FieldStatus.AI_SUGGESTED
        and leds.display == "PWR (green), RUN (blue), ERR (red)"
    )
    assert leds.observations[0].source.method == Method.VISION
    assert p.fields["ui.buttons"].display == "RESET"

    # Agrees with parsed values: extra evidence, parsed reading still wins
    for key, value in (("product.model", "IGW-485C"), ("product.revision", "B")):
        f = p.fields[key]
        assert f.status == FieldStatus.EXTRACTED and f.display == value
        assert f.observations[-1].source.method == Method.VISION
        assert f.observations[0].source.method != Method.VISION

    checks = sorted(w.message for w in p.warnings if w.code == "image_check")
    assert checks == [
        "J5 is on PCB_top.png but not in the pin map",
        "U3 is marked 'TJA1051T' on PCB_top.png, but the BOM lists TCAN1042HGVDRQ1",
    ]
    img = p.images[0]
    by_label = {i.label: i for i in img.items}
    assert by_label["J1"].check == "match" and by_label["J1"].bbox == [0.075, 0.18, 0.1167, 0.3]
    assert by_label["J5"].check == "only_image" and by_label["U3"].check == "mismatch"
    assert (
        p.files[[f.name for f in p.files].index("PCB_top.png")].status == SourceFileStatus.AI_READ
    )
    assert p.stats.fields_ai_suggested == 2 and p.stats.image_mismatches == 2
    assert p.stats.files_pending_ai == 0 and p.stats.files_ai_read == 1


def test_disagreeing_revision_is_a_conflict(files) -> None:
    board = BOARD | {"markings": [{"text": "IGW-485C REV C"}]}
    a = _board(files, board)
    f = build_profile(files, vision={str(a.file_id): a}).fields["product.revision"]
    assert f.status == FieldStatus.CONFLICT and f.display == "B"  # the parsed value still wins
    assert any(o.display == "C" for o in f.observations)


def test_missing_connector_is_reported(files) -> None:
    board = BOARD | {"connectors": [{"label": "J1"}, {"label": "J2"}, {"label": "J4"}]}
    a = _board(files, board)
    p = build_profile(files, vision={str(a.file_id): a})
    assert "J3 is in the pin map but was not found on any PCB image" in [
        w.message for w in p.warnings
    ]


def test_stale_or_absent_analysis_is_ignored(files) -> None:
    a = _board(files, sha256="0" * 64)  # the file changed since it was read
    p = build_profile(files, vision={str(a.file_id): a})
    assert "ui.leds" not in p.fields and p.images == []
    assert p.stats.files_pending_ai == 1


def test_vision_never_reads_electrical_values(files) -> None:
    board = BOARD | {"markings": [{"text": "INPUT 12V 2A"}, {"text": "Rev 3"}]}
    a = _board(files, board)
    p = build_profile(files, vision={str(a.file_id): a})
    vision_keys = {
        k
        for k, f in p.fields.items()
        if any(o.source.method == Method.VISION for o in f.observations)
    }
    assert vision_keys <= {
        "product.model",
        "product.revision",
        "ui.leds",
        "ui.buttons",
        "ui.switches",
    }


# --- scanned PDFs ------------------------------------------------------------------------


def _scanned_pdf(tmp_path: Path) -> InputFile:
    """A PDF whose only page is a picture: no text layer."""
    src = pymupdf.open()
    page = src.new_page(width=300, height=200)
    page.insert_text((20, 50), "Input voltage: 12-24 V", fontsize=14)
    png = page.get_pixmap().tobytes("png")
    doc = pymupdf.open()
    doc.new_page(width=300, height=200).insert_image(pymupdf.Rect(0, 0, 300, 200), stream=png)
    path = tmp_path / "scan.pdf"
    doc.save(path)
    return InputFile(uuid.uuid4(), "scan.pdf", "spec_sheet", "abc", path)


def test_scanned_pdf_transcript_gives_ai_suggestions(tmp_path: Path) -> None:
    f = _scanned_pdf(tmp_path)
    assert not has_text_layer(f.path)
    p = build_profile([f])
    assert p.files[0].status == SourceFileStatus.PENDING_AI

    pages = read_pages(f.path, lambda prompt, png: "```markdown\nInput voltage: 12-24 V\n```")
    assert pages == [PageText(page=1, text="Input voltage: 12-24 V")]
    a = VisionAnalysis(
        file_id=f.file_id,
        sha256="abc",
        model="fake-vl",
        prompt_version="1",
        type="pages",
        pages=pages,
    )
    p = build_profile([f], vision={str(f.file_id): a})
    field = p.fields["power.input_voltage"]
    assert field.status == FieldStatus.AI_SUGGESTED and field.display.startswith("12")
    src = field.observations[0].source
    assert (
        src.method == Method.VISION and src.locator.startswith("page=1;") and src.confidence <= 0.5
    )
    assert p.files[0].status == SourceFileStatus.AI_READ


# --- image preparation -------------------------------------------------------------------


def test_large_images_are_scaled_and_prompted_with_size(tmp_path: Path) -> None:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2560, 1600), True)  # with alpha
    pix.set_rect(pix.irect, (10, 120, 40, 255))
    path = tmp_path / "big.png"
    pix.save(path)
    png, w, h = image_png(path)
    assert (w, h) == (MAX_SIDE, MAX_SIDE * 1600 // 2560) and png.startswith(b"\x89PNG")

    seen: list[str] = []

    def call(prompt: str, data: bytes) -> str:
        seen.append(prompt)
        return '{"summary": "a board"}'

    reading, w2, h2 = read_image(path, call)
    assert reading.summary == "a board" and (w2, h2) == (w, h)
    assert f"{MAX_SIDE} x {h} pixels" in seen[0]


def test_wrong_ai_suggestions_can_be_rejected(files) -> None:
    from app.profile.review import Decision, DecisionError, apply_decisions, finalize, validate

    a = _board(files, BOARD | {"switches": [{"label": "SWD"}]})
    p = build_profile(files, vision={str(a.file_id): a})
    assert p.fields["ui.switches"].status == FieldStatus.AI_SUGGESTED

    def d(key: str, action: str) -> Decision:
        return Decision(field_key=key, action=action, decided_by="t")  # type: ignore[arg-type]

    with pytest.raises(DecisionError, match="Only AI suggestions"):
        validate(p, d("product.model", "reject"))  # has parsed readings: edit it instead
    reviewed = apply_decisions(
        p,
        [
            d("ui.switches", "reject"),
            d("ui.leds", "accept"),
            d("ui.buttons", "accept"),
            d("environmental.operating_temperature", "accept"),
        ],
    )
    assert reviewed.fields["ui.switches"].display == "Rejected (AI suggestion)"
    approved = finalize(reviewed)
    assert "ui.switches" not in approved.fields
    assert approved.fields["ui.leds"].status == FieldStatus.APPROVED


def test_close_ups_reread_markings(tmp_path: Path) -> None:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 800, 500), False)
    pix.set_rect(pix.irect, (20, 90, 40))
    path = tmp_path / "board.png"
    pix.save(path)
    board = (
        '{"components": [{"ref": "U3", "marking": "TJA1O51", "box": [100, 100, 160, 140]},'
        ' {"ref": "U9", "marking": "X", "box": null},'
        ' {"ref": "U5", "marking": "SHT40", "box": [300, 100, 330, 120]}],'
        ' "connectors": [{"label": "", "type": "header", "box": [400, 300, 480, 330]}]}'
    )
    sizes: list[int] = []

    def call(prompt: str, data: bytes) -> str:
        if "close-up" not in prompt:
            return board
        sizes.append(len(data))
        if "board: U3." in prompt:
            return '{"text": "TJA1051T/3", "label": "U3"}'
        if "board: U5." in prompt:  # read only the silkscreen: keep the first marking
            return '{"text": "U5", "label": "U5"}'
        return '{"text": "", "label": "J5"}'

    reading, _, _ = read_image(path, call)
    u3 = reading.components[0]
    assert u3.marking == "TJA1051T/3" and u3.first_marking == "TJA1O51" and u3.zoomed
    assert reading.components[1].marking == "X" and not reading.components[1].zoomed  # no box
    assert reading.components[2].marking == "SHT40" and reading.components[2].zoomed
    assert reading.connectors[0].label == "J5"
    assert len(sizes) == 3

    plain, _, _ = read_image(path, lambda p, d: board, zoom=False)
    assert plain.components[0].marking == "TJA1O51"
