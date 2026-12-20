"""HardwareProfile: the single source of truth every generated document is rendered from.

Every value carries provenance (which file, where in it, the raw text, how it was read),
so an engineer can verify it at Gate 1 and the renderer never has to trust the LLM.
"""

import hashlib
import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from app.profile.conditions import MeasurementCondition

SCHEMA_VERSION = "1.4"  # Optional structured provenance and source/page accounting.


class Method(StrEnum):
    DETERMINISTIC = "deterministic"  # parsed from structured data (cells, config keys)
    TEXT_PATTERN = "text_pattern"  # matched in free text (README, PDF text lines)
    OCR = "ocr"
    LLM = "llm"
    VISION = "vision"  # read from an image (or a scanned page) by the vision model
    SENTENCE = "sentence"  # stated in a sentence ("shall accept a supply voltage of ...")
    MANUAL = "manual"


# Readings that can be misread: made by a model, or taken out of a sentence. They never win
# over a parsed value, and a field supported only by them is a suggestion until an engineer
# accepts it at Gate 1.
AI_METHODS = frozenset({Method.OCR, Method.LLM, Method.VISION, Method.SENTENCE})


class Provenance(BaseModel):
    coordinates: dict = Field(default_factory=dict)
    section: str | None = None
    requirement_id: str | None = None
    source_revision: str | None = None
    file_id: uuid.UUID | None = None  # None for manual edits made at Gate 1
    file_name: str
    file_kind: str
    locator: str  # "sheet=Pins;row=14", "page=3;table=2;row=5", "key=uart.baud", "line=42"
    raw_text: str  # exact source snippet, shown next to the value at Gate 1
    method: Method = Method.DETERMINISTIC
    confidence: float = 1.0


class Measure(BaseModel):
    """A physical quantity in its canonical unit (V, A, W, degC, mm, g, Hz, bps, %)."""

    min: float | None = None
    typ: float | None = None
    max: float | None = None
    unit: str | None = None

    def is_empty(self) -> bool:
        return self.min is None and self.typ is None and self.max is None


Value = Measure | bool | int | float | str


class Observation(BaseModel):
    measurement_condition: MeasurementCondition | None = None
    """One reading of a field from one place in one file."""

    value: Value
    display: str  # human-readable original, e.g. "9–36 VDC"
    source: Provenance
    conditions: str | None = None  # test / operating conditions written next to the value


class FieldStatus(StrEnum):
    EXTRACTED = "extracted"  # found, all sources agree
    CONFLICT = "conflict"  # sources disagree: engineer must resolve at Gate 1
    MISSING = "missing"  # required but not found: AI-assisted fill (Phase 4) or manual
    AI_SUGGESTED = "ai_suggested"  # only model readings (vision / OCR): confirm at Gate 1
    APPROVED = "approved"  # confirmed by an engineer at Gate 1
    EDITED = "edited"  # value typed by an engineer at Gate 1


class ProfileField(BaseModel):
    measurement_condition: MeasurementCondition | None = None
    key: str  # "power.input_voltage", "component.MAX3485.power.input_voltage"
    label: str
    category: str
    value: Value | None = None
    display: str | None = None
    status: FieldStatus
    required: bool = False
    observations: list[Observation] = Field(default_factory=list)
    note: str | None = None
    conditions: str | None = None  # from the winning reading; documents print it with the value


PinDirection = Literal["in", "out", "bidir", "power", "ground", "nc", "analog", "unknown"]


class Pin(BaseModel):
    connector: str
    pin: str
    signal: str
    direction: PinDirection = "unknown"
    voltage: Measure | None = None
    function: str | None = None
    notes: str | None = None
    source: Provenance


class BomLine(BaseModel):
    refs: list[str]
    quantity: int
    value: str | None = None
    mpn: str | None = None
    manufacturer: str | None = None
    footprint: str | None = None
    description: str | None = None
    dnp: bool = False
    source: Provenance


class KeptTable(BaseModel):
    """A source table kept as written, printed in documents unchanged (a wiring list)."""

    kind: str  # "wiring"
    title: str
    columns: list[str]
    rows: list[list[str]]
    source: Provenance


class Interface(BaseModel):
    type: str  # RS485, CAN, UART, I2C, SPI, USB, Ethernet, Power
    connector: str | None = None
    signals: list[str]
    source: Provenance


class SourceFileStatus(StrEnum):
    PARSED = "parsed"
    PENDING_AI = "pending_ai"  # images / scanned pages not yet read by the vision model
    AI_READ = "ai_read"  # read by the vision model; its readings are suggestions
    SKIPPED = "skipped"
    FAILED = "failed"


class SourceFile(BaseModel):
    classification_origin: str = "legacy"
    classification_reason: str | None = None
    pages: list[dict] = Field(default_factory=list)
    file_id: uuid.UUID
    name: str
    kind: str
    sha256: str
    status: SourceFileStatus
    role: str | None = None  # "product", "component:MAX3485"
    message: str | None = None


ImageItemKind = Literal["connector", "marking", "component", "led", "button", "switch", "other"]
CheckResult = Literal["match", "mismatch", "only_image", "info"]


class ImageItem(BaseModel):
    """Something the vision model saw, and what the checks made of it."""

    kind: ImageItemKind
    label: str  # "J2", "U3", "PWR", "IGW-485C"
    text: str | None = None  # marking / extra text read on the part
    bbox: list[float] | None = None  # x0, y0, x1, y1 as fractions of width / height
    check: CheckResult = "info"
    note: str | None = None


class ImageFindings(BaseModel):
    file_id: uuid.UUID
    file_name: str
    kind: str
    model: str
    width: int
    height: int
    items: list[ImageItem] = Field(default_factory=list)
    summary: str | None = None  # model's one-line description


class ExtractionWarning(BaseModel):
    code: str  # "bom_qty_mismatch", "unparsed_value", "unreadable_file", ...
    message: str
    file_name: str | None = None
    locator: str | None = None
    fields: list[str] = Field(default_factory=list)  # profile fields it is about (checks)
    # Gate 1 answer to a check: "ok" (confirmed correct) or "ask" (question for the
    # hardware team; its fields are held out of documents until answered).
    resolution: Literal["ok", "ask"] | None = None
    resolved_by: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def id(self) -> str:
        """Stable while the finding is the same; changes when the values in it change, so
        an old answer never covers a new problem."""
        return hashlib.sha1(f"{self.code}|{self.message}".encode()).hexdigest()[:12]


class LeftOut(BaseModel):
    """A field kept out of the approved profile, so out of every document."""

    key: str
    label: str
    reason: Literal["removed", "ask", "rejected"]
    was: str | None = None  # the value the files gave
    note: str | None = None


class ProfileStats(BaseModel):
    fields_total: int = 0
    fields_extracted: int = 0
    fields_conflict: int = 0
    fields_missing: int = 0
    fields_approved: int = 0
    fields_edited: int = 0
    open_items: int = 0  # conflicts + missing + AI suggestions still to decide at Gate 1
    bom_lines: int = 0
    bom_parts: int = 0
    pins: int = 0
    interfaces: int = 0
    files_parsed: int = 0
    files_pending_ai: int = 0
    files_ai_read: int = 0
    fields_ai_suggested: int = 0
    image_mismatches: int = 0
    warnings: int = 0


class HardwareProfile(BaseModel):
    schema_version: str = SCHEMA_VERSION
    generated_at: datetime
    fields: dict[str, ProfileField] = Field(default_factory=dict)
    bom: list[BomLine] = Field(default_factory=list)
    pins: list[Pin] = Field(default_factory=list)
    interfaces: list[Interface] = Field(default_factory=list)
    tables: list[KeptTable] = Field(default_factory=list)
    files: list[SourceFile] = Field(default_factory=list)
    images: list[ImageFindings] = Field(default_factory=list)
    warnings: list[ExtractionWarning] = Field(default_factory=list)
    left_out: list[LeftOut] = Field(default_factory=list)
    stats: ProfileStats = Field(default_factory=ProfileStats)


OPEN_STATUSES = frozenset({FieldStatus.CONFLICT, FieldStatus.MISSING, FieldStatus.AI_SUGGESTED})


def count_stats(profile: HardwareProfile) -> ProfileStats:
    fields = profile.fields.values()

    def n(status: FieldStatus) -> int:
        return sum(f.status == status for f in fields)

    return ProfileStats(
        fields_total=len(profile.fields),
        fields_extracted=n(FieldStatus.EXTRACTED),
        fields_conflict=n(FieldStatus.CONFLICT),
        fields_missing=n(FieldStatus.MISSING),
        fields_approved=n(FieldStatus.APPROVED),
        fields_edited=n(FieldStatus.EDITED),
        open_items=sum(f.status in OPEN_STATUSES for f in fields),
        bom_lines=len(profile.bom),
        bom_parts=sum(b.quantity for b in profile.bom if not b.dnp),
        pins=len(profile.pins),
        interfaces=len(profile.interfaces),
        files_parsed=sum(s.status == SourceFileStatus.PARSED for s in profile.files),
        files_pending_ai=sum(s.status == SourceFileStatus.PENDING_AI for s in profile.files),
        files_ai_read=sum(s.status == SourceFileStatus.AI_READ for s in profile.files),
        fields_ai_suggested=n(FieldStatus.AI_SUGGESTED),
        image_mismatches=sum(
            i.check in ("mismatch", "only_image") for img in profile.images for i in img.items
        ),
        warnings=len(profile.warnings),
    )
