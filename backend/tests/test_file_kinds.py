import pytest

from app.models.file import FileKind
from app.services.file_kinds import detect_kind, is_allowed


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Gateway_BOM_v2.xlsx", FileKind.BOM),
        ("bill-of-materials.csv", FileKind.BOM),
        ("pinout.xlsx", FileKind.PIN_MAPPING),
        ("PinMap.csv", FileKind.PIN_MAPPING),
        ("connector_table.xlsx", FileKind.PIN_MAPPING),
        ("electrical_specs.xlsx", FileKind.SPEC_SHEET),
        ("MAX3485.pdf", FileKind.DATASHEET),
        ("main_schematic_revB.pdf", FileKind.SCHEMATIC),
        ("board.kicad_sch", FileKind.SCHEMATIC),
        ("installation_manual.pdf", FileKind.EXISTING_DOC),
        ("config.yaml", FileKind.FIRMWARE_CONFIG),
        ("board_config.h", FileKind.FIRMWARE_CONFIG),
        ("README.md", FileKind.README),
        ("notes.md", FileKind.EXISTING_DOC),
        ("PCB_top.jpg", FileKind.PCB_IMAGE),
        ("product-front.png", FileKind.PRODUCT_IMAGE),
    ],
)
def test_detect_kind(name: str, kind: FileKind) -> None:
    assert detect_kind(name) == kind


def test_allowed_extensions() -> None:
    assert is_allowed("bom.XLSX")
    assert not is_allowed("setup.exe")
    assert not is_allowed("noext")
