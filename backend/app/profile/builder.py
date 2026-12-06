"""Build a HardwareProfile from a project's files. Pure function of the inputs (no DB),
so it runs the same in the worker, in tests and in the evaluation harness."""

import re
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.extractors.firmware import extract_firmware
from app.extractors.markdown import extract_markdown
from app.extractors.pdf import extract_pdf
from app.extractors.spreadsheet import extract_spreadsheet
from app.profile.catalog import CATALOG
from app.profile.interfaces import derive_interfaces
from app.profile.precedence import rank
from app.profile.schema import (
    BomLine,
    ExtractionWarning,
    FieldStatus,
    HardwareProfile,
    Measure,
    Method,
    Observation,
    Pin,
    ProfileField,
    ProfileStats,
    SourceFile,
    SourceFileStatus,
    Value,
)
from app.profile.units import measures_equal

SPREADSHEET_EXT = {".csv", ".tsv", ".xlsx", ".xlsm"}
CONFIG_EXT = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".h", ".hpp", ".dts"}
TEXT_EXT = {".md", ".txt", ".rst"}
IMAGE_KINDS = {"product_image", "pcb_image"}


# ------------------------------------------------------------------ component detection


def _norm_pn(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def component_for(file: InputFile, mpns: list[str]) -> str | None:
    """A datasheet whose name matches a BOM part number is that component's datasheet:
    'MAX3485.pdf' ~ 'MAX3485ESA+'. Returns the BOM MPN, or None for product-level files."""
    for word in re.split(r"[\s_\-]+", file.name.rsplit(".", 1)[0]):
        w = _norm_pn(word)
        if len(w) < 4:
            continue
        for mpn in mpns:
            n = _norm_pn(mpn)
            if len(n) >= 4 and (n.startswith(w) or w.startswith(n)):
                return mpn
    return None


def _component_key(mpn: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", mpn).strip("_")


# ------------------------------------------------------------------ value comparison


def _text(v: Value) -> str:
    return " ".join(str(v).casefold().split())


def agree(a: Value, b: Value) -> bool:
    """Do two readings say the same thing? A typical value inside a stated range agrees."""
    if isinstance(a, Measure) and isinstance(b, Measure):
        if measures_equal(a, b):
            return True
        if a.unit != b.unit:
            return False
        # Partial information is not a contradiction: compare only what both state.
        shared = [
            (x, y)
            for x, y in ((a.min, b.min), (a.typ, b.typ), (a.max, b.max))
            if x is not None and y is not None
        ]
        if shared:
            return all(abs(x - y) <= 1e-6 * max(1.0, abs(x), abs(y)) for x, y in shared)
        # A single configured / typical value agrees with a rated range that contains it.
        for single, rng in ((a, b), (b, a)):
            if single.typ is not None and single.min is None and single.max is None:
                lo_ok = rng.min is None or rng.min <= single.typ
                hi_ok = rng.max is None or single.typ <= rng.max
                if (rng.min is not None or rng.max is not None) and lo_ok and hi_ok:
                    return True
        return False
    if isinstance(a, Measure) or isinstance(b, Measure):
        return False
    ta, tb = _text(a), _text(b)
    return ta == tb or (len(ta) >= 3 and len(tb) >= 3 and (ta in tb or tb in ta))


# ------------------------------------------------------------------ extraction dispatch


def _extract(file: InputFile, role: str) -> tuple[ExtractionResult, SourceFileStatus, str | None]:
    ext = file.path.suffix.lower()
    is_component = role.startswith("component:")

    if file.kind in IMAGE_KINDS:
        return (
            ExtractionResult(),
            SourceFileStatus.PENDING_AI,
            "Images are read by the vision model (Phase 4)",
        )
    if ext in {".kicad_sch", ".kicad_pcb", ".net", ".sch"}:
        return (
            ExtractionResult(),
            SourceFileStatus.PENDING_AI,
            "Schematic parsing is planned for Phase 4",
        )
    if ext in SPREADSHEET_EXT:
        return extract_spreadsheet(file), SourceFileStatus.PARSED, None
    if ext in CONFIG_EXT:
        return extract_firmware(file), SourceFileStatus.PARSED, None
    if ext in TEXT_EXT:
        return extract_markdown(file), SourceFileStatus.PARSED, None
    if ext == ".pdf":
        if file.kind == "schematic":
            return (
                ExtractionResult(),
                SourceFileStatus.PENDING_AI,
                "Schematics are read by the vision model (Phase 4)",
            )
        # A component's pinout / ordering table is not the product's pin map or BOM.
        res, has_text = extract_pdf(file, allow_pins=not is_component, allow_bom=not is_component)
        if not has_text:
            return res, SourceFileStatus.PENDING_AI, "No text layer: needs OCR / vision (Phase 4)"
        return res, SourceFileStatus.PARSED, None
    if ext == ".xls":
        return ExtractionResult(), SourceFileStatus.SKIPPED, "Legacy .xls: re-save as .xlsx"
    return (
        ExtractionResult(),
        SourceFileStatus.SKIPPED,
        f"No extractor for {ext or 'this file'} yet",
    )


# ------------------------------------------------------------------ merge


def _sort_key(obs: Observation, category: str) -> tuple[int, int, float]:
    method_rank = 0 if obs.source.method == Method.DETERMINISTIC else 1
    return (rank(category, obs.source.file_kind), method_rank, -obs.source.confidence)


def _merge_fields(raw: list[RawField]) -> dict[str, ProfileField]:
    grouped: dict[str, list[RawField]] = defaultdict(list)
    for f in raw:
        grouped[f.key].append(f)

    fields: dict[str, ProfileField] = {}
    for key, items in grouped.items():
        first = items[0]
        rank_category = "component" if key.startswith("component.") else first.category
        observations = sorted(
            (Observation(value=f.value, display=f.display, source=f.source) for f in items),
            key=lambda o: _sort_key(o, rank_category),
        )
        # Drop exact duplicate readings from the same place
        seen: set[tuple[str, str]] = set()
        unique = []
        for o in observations:
            sig = (str(o.source.file_id) + o.source.locator, o.display)
            if sig not in seen:
                seen.add(sig)
                unique.append(o)
        winner = unique[0]
        disagree = [o for o in unique[1:] if not agree(winner.value, o.value)]
        note = None
        if disagree:
            names = sorted({o.source.file_name for o in disagree})
            note = f"{len(disagree)} other reading(s) disagree ({', '.join(names)})"
        fields[key] = ProfileField(
            key=key,
            label=first.label,
            category=first.category,
            value=winner.value,
            display=winner.display,
            status=FieldStatus.CONFLICT if disagree else FieldStatus.EXTRACTED,
            required=any(f.required for f in items),
            observations=unique,
            note=note,
        )
    return fields


def _dedupe_pins(pins: list[Pin], warnings: list[ExtractionWarning]) -> list[Pin]:
    by_id: dict[tuple[str, str], list[Pin]] = defaultdict(list)
    for p in pins:
        by_id[(p.connector.upper(), p.pin.upper())].append(p)
    out = []
    for (conn, pin), group in by_id.items():
        group.sort(key=lambda p: rank("pins", p.source.file_kind))
        keep = group[0]
        for other in group[1:]:
            if other.signal.strip().upper() != keep.signal.strip().upper():
                warnings.append(
                    ExtractionWarning(
                        code="pin_conflict",
                        message=f"{conn} pin {pin}: '{keep.signal}' ({keep.source.file_name}) vs "
                        f"'{other.signal}' ({other.source.file_name})",
                        file_name=other.source.file_name,
                        locator=other.source.locator,
                    )
                )
        out.append(keep)
    return out


def _check_bom(bom: list[BomLine], warnings: list[ExtractionWarning]) -> None:
    seen: dict[str, BomLine] = {}
    for line in bom:
        for ref in line.refs:
            prev = seen.get(ref.upper())
            if prev is not None and prev is not line:
                warnings.append(
                    ExtractionWarning(
                        code="bom_duplicate_ref",
                        message=f"Reference {ref} appears in more than one BOM line",
                        file_name=line.source.file_name,
                        locator=line.source.locator,
                    )
                )
            seen[ref.upper()] = line


# ------------------------------------------------------------------ public entry point


def build_profile(
    files: list[InputFile], on_file: Callable[[int, int, str], None] | None = None
) -> HardwareProfile:
    """on_file(index, total, name) is called before each file (progress reporting)."""
    warnings: list[ExtractionWarning] = []
    sources: list[SourceFile] = []
    raw_fields: list[RawField] = []
    bom: list[BomLine] = []
    pins: list[Pin] = []

    # Pass 1: spreadsheets first, so BOM part numbers are known before reading datasheets.
    ordered = sorted(files, key=lambda f: (f.path.suffix.lower() not in SPREADSHEET_EXT, f.name))
    mpns: list[str] = []
    for i, file in enumerate(ordered):
        if on_file:
            on_file(i, len(ordered), file.name)
        role = "product"
        if file.path.suffix.lower() == ".pdf" and file.kind in {"datasheet", "existing_doc"}:
            mpn = component_for(file, mpns)
            if mpn:
                role = f"component:{mpn}"
        try:
            res, status, message = _extract(file, role)
        except Exception as exc:  # one bad file must not sink the whole profile
            res, status, message = ExtractionResult(), SourceFileStatus.FAILED, str(exc)[:300]
            warnings.append(
                ExtractionWarning(code="extractor_error", message=message, file_name=file.name)
            )

        if role.startswith("component:"):
            prefix = f"component.{_component_key(role.split(':', 1)[1])}."
            for f in res.fields:
                f.key = prefix + f.key
                f.category = "component"
                f.required = False

        raw_fields += res.fields
        bom += res.bom
        pins += res.pins
        warnings += res.warnings
        mpns += [b.mpn for b in res.bom if b.mpn]
        sources.append(
            SourceFile(
                file_id=file.file_id,
                name=file.name,
                kind=file.kind,
                sha256=file.sha256,
                status=status,
                role=role,
                message=message,
            )
        )

    fields = _merge_fields(raw_fields)
    for fd in CATALOG:
        if fd.required and fd.key not in fields:
            fields[fd.key] = ProfileField(
                key=fd.key,
                label=fd.label,
                category=fd.category,
                status=FieldStatus.MISSING,
                required=True,
                note="Not found in any file: fill at Gate 1 or via AI-assisted extraction",
            )

    pins = _dedupe_pins(pins, warnings)
    _check_bom(bom, warnings)
    interfaces = derive_interfaces(pins)

    ordered_fields = dict(sorted(fields.items(), key=lambda kv: kv[0]))
    stats = ProfileStats(
        fields_total=len(ordered_fields),
        fields_extracted=sum(f.status == FieldStatus.EXTRACTED for f in ordered_fields.values()),
        fields_conflict=sum(f.status == FieldStatus.CONFLICT for f in ordered_fields.values()),
        fields_missing=sum(f.status == FieldStatus.MISSING for f in ordered_fields.values()),
        bom_lines=len(bom),
        bom_parts=sum(b.quantity for b in bom if not b.dnp),
        pins=len(pins),
        interfaces=len(interfaces),
        files_parsed=sum(s.status == SourceFileStatus.PARSED for s in sources),
        files_pending_ai=sum(s.status == SourceFileStatus.PENDING_AI for s in sources),
        warnings=len(warnings),
    )
    return HardwareProfile(
        generated_at=datetime.now(UTC),
        fields=ordered_fields,
        bom=bom,
        pins=pins,
        interfaces=interfaces,
        files=sources,
        warnings=warnings,
        stats=stats,
    )
