import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.profile.schema import (
    BomLine,
    ExtractionWarning,
    KeptTable,
    Method,
    Pin,
    Provenance,
    Value,
)


@dataclass(frozen=True)
class InputFile:
    file_id: uuid.UUID
    name: str
    kind: str
    sha256: str
    path: Path
    classification_origin: str = "filename"

    def prov(
        self, locator: str, raw_text: str, method: Method = Method.DETERMINISTIC, conf: float = 1.0
    ) -> Provenance:
        from app.profile.provenance import normalize_locator

        return Provenance(
            coordinates=normalize_locator(locator),
            file_id=self.file_id,
            file_name=self.name,
            file_kind=self.kind,
            locator=locator.split(";cells=", 1)[0],
            raw_text=raw_text[:500],
            method=method,
            confidence=conf,
        )


@dataclass
class RawField:
    """A field reading before merging. Keys are product-level; the builder namespaces
    component datasheet readings under component.<MPN>."""

    key: str
    label: str
    category: str
    value: Value
    display: str
    source: Provenance
    required: bool = False
    conditions: str | None = None  # "at 24 V", "RS485 lines": shown with the value


@dataclass
class ExtractionResult:
    fields: list[RawField] = field(default_factory=list)
    bom: list[BomLine] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    warnings: list[ExtractionWarning] = field(default_factory=list)
    tables: list[KeptTable] = field(default_factory=list)

    def extend(self, other: "ExtractionResult") -> None:
        self.fields += other.fields
        self.bom += other.bom
        self.pins += other.pins
        self.warnings += other.warnings
        self.tables += other.tables

    def warn(
        self, code: str, message: str, file: InputFile | None = None, locator: str | None = None
    ):
        self.warnings.append(
            ExtractionWarning(
                code=code, message=message, file_name=file.name if file else None, locator=locator
            )
        )


def cell(v: object) -> str:
    """Normalize a table cell to a stripped string ('' for empty)."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return " ".join(str(v).replace("ﬁ", "fi").replace("ﬂ", "fl").split())
