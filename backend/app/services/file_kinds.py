"""Guess what an uploaded engineering file is from its name and extension.

This is a first guess only: the engineer can change the kind in the UI, and
Phase 2 extractors may refine it by looking at the content.
"""

import re
from pathlib import PurePath

from app.extractors.gerber import FAB_EXT
from app.models.file import FileKind

SPREADSHEET_EXT = {".csv", ".tsv", ".xlsx", ".xlsm", ".xls"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
CONFIG_EXT = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".h", ".hpp", ".dts"}
SCHEMATIC_EXT = {".kicad_sch", ".kicad_pcb", ".net", ".sch"}
DOC_EXT = {".docx", ".docm", ".doc", ".html", ".htm", ".rst"}
TEXT_EXT = {".md", ".txt"}
PDF_EXT = {".pdf"}

ALLOWED_EXTENSIONS = (
    SPREADSHEET_EXT
    | IMAGE_EXT
    | CONFIG_EXT
    | SCHEMATIC_EXT
    | DOC_EXT
    | TEXT_EXT
    | PDF_EXT
    | FAB_EXT
    | {".zip"}
)

_PCB_WORDS = {"pcb", "pcba", "board", "top", "bottom", "layout", "silkscreen", "assembly"}
_SCHEMATIC_WORDS = {"schematic", "schematics", "sch", "schem", "circuit"}


def _tokens(stem: str) -> set[str]:
    # Split camelCase too: "PinMap" -> "pin", "map"
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", stem)
    return {t for t in re.split(r"[^a-z0-9]+", spaced.lower()) if t}


def _is_spec(tokens: set[str]) -> bool:
    """Requirement and specification documents are the authority on the product's values."""
    return bool(
        tokens & {"spec", "specs", "specification", "specifications", "hrs", "srs", "requirement",
                  "requirements"}
    )  # fmt: skip


def _is_pin_word(tokens: set[str]) -> bool:
    return any(
        t.startswith("pin") or t in {"io", "gpio", "connector", "connectors"} for t in tokens
    )


def is_allowed(filename: str) -> bool:
    return PurePath(filename).suffix.lower() in ALLOWED_EXTENSIONS


def detect_kind(filename: str) -> FileKind:
    path = PurePath(filename)
    ext = path.suffix.lower()
    tokens = _tokens(path.stem)

    if ext in FAB_EXT or ext == ".zip":
        return FileKind.GERBER
    if ext in SCHEMATIC_EXT:
        return FileKind.SCHEMATIC
    if ext in IMAGE_EXT:
        if tokens & _SCHEMATIC_WORDS:
            return FileKind.SCHEMATIC
        return FileKind.PCB_IMAGE if tokens & _PCB_WORDS else FileKind.PRODUCT_IMAGE
    if ext in SPREADSHEET_EXT:
        if "bom" in tokens or ("bill" in tokens and tokens & {"material", "materials"}):
            return FileKind.BOM
        if _is_pin_word(tokens):
            return FileKind.PIN_MAPPING
        return FileKind.SPEC_SHEET
    if ext in PDF_EXT:
        if tokens & _SCHEMATIC_WORDS:
            return FileKind.SCHEMATIC
        if any(t in {"manual", "guide", "userguide", "operation", "functional"} for t in tokens):
            return FileKind.EXISTING_DOC
        if _is_spec(tokens):
            return FileKind.SPEC_SHEET
        return FileKind.DATASHEET
    if ext in CONFIG_EXT:
        return FileKind.FIRMWARE_CONFIG
    if ext in TEXT_EXT:
        return FileKind.README if "readme" in tokens else FileKind.EXISTING_DOC
    if ext in DOC_EXT:
        return FileKind.SPEC_SHEET if _is_spec(tokens) else FileKind.EXISTING_DOC
    return FileKind.OTHER
