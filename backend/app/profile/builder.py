"""Build a HardwareProfile from a project's files. Pure function of the inputs (no DB),
so it runs the same in the worker, in tests and in the evaluation harness."""

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.extractors.classification import classify_content
from app.extractors.firmware import extract_firmware
from app.extractors.gerber import FAB_EXT, extract_gerber, is_gerber_zip
from app.extractors.markdown import extract_markdown
from app.extractors.pdf import extract_pdf, first_page_text
from app.extractors.pdf_layout import classify_pdf_pages
from app.extractors.pictures import count_pictures
from app.extractors.spreadsheet import extract_spreadsheet
from app.extractors.wordhtml import HTML_EXT, WORD_EXT, extract_document
from app.profile.catalog import CATALOG, match_label
from app.profile.checks import refresh as refresh_checks
from app.profile.conditions import parse_conditions
from app.profile.interfaces import derive_interfaces
from app.profile.precedence import Overrides, rank
from app.profile.provenance import normalize_locator
from app.profile.schema import (
    AI_METHODS,
    BomLine,
    ExtractionWarning,
    FieldStatus,
    HardwareProfile,
    KeptTable,
    Measure,
    Method,
    Observation,
    Pin,
    ProfileField,
    SourceFile,
    SourceFileStatus,
    Value,
    count_stats,
)
from app.profile.units import measures_equal
from app.vision.findings import apply_vision
from app.vision.schema import VisionAnalysis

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


def component_in_text(text: str, mpns: list[str]) -> str | None:
    """A chip datasheet saved under its literature number ("slls557g.pdf") still names the
    part at the top of page 1. Only a part number on the BOM counts."""
    top = _norm_pn(" ".join(text.split())[:400])
    for mpn in sorted(mpns, key=len, reverse=True):
        n = _norm_pn(mpn)
        # Datasheets name the family, the BOM the full order code: try shorter stems too.
        for cut in range(len(n), max(6, len(n) - 6) - 1, -1):
            if len(n[:cut]) >= 6 and n[:cut] in top and re.search(r"\d", n[:cut]):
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


def _from_transcript(file: InputFile, analysis: VisionAnalysis) -> ExtractionResult:
    """Fields from the vision model's transcript of a scanned PDF. Only labelled values
    are kept (not pins or BOM lines), and every one is an AI reading to confirm."""
    res = ExtractionResult()
    for page in analysis.pages:
        part = extract_markdown(file, page.text, method=Method.VISION)
        for f in part.fields:
            f.source.locator = f"page={page.page};{f.source.locator}"
            f.source.confidence = min(f.source.confidence, 0.5)
        res.fields += part.fields
    return res


def _extract(
    file: InputFile, role: str, analysis: VisionAnalysis | None = None, pdf_max_pages: int = 200
) -> tuple[ExtractionResult, SourceFileStatus, str | None]:
    ext = file.path.suffix.lower()
    is_component = role.startswith("component:")
    if not file.path.is_file():
        result = ExtractionResult()
        result.warn("unreadable_file", "Source file is missing from storage", file)
        return result, SourceFileStatus.FAILED, "Source file is missing from storage"

    if file.kind in IMAGE_KINDS:
        if analysis is not None and analysis.type == "image":
            return ExtractionResult(), SourceFileStatus.AI_READ, f"Read by {analysis.model}"
        return (
            ExtractionResult(),
            SourceFileStatus.PENDING_AI,
            "Not read yet: run Analyze images",
        )
    if ext in {".kicad_sch", ".kicad_pcb", ".net", ".sch"}:
        return (
            ExtractionResult(),
            SourceFileStatus.SKIPPED,
            "Schematic parsing is not supported yet",
        )
    if ext in SPREADSHEET_EXT:
        return extract_spreadsheet(file), SourceFileStatus.PARSED, None
    if ext in CONFIG_EXT:
        return extract_firmware(file), SourceFileStatus.PARSED, None
    if ext in TEXT_EXT:
        return extract_markdown(file), SourceFileStatus.PARSED, None
    if ext in WORD_EXT | HTML_EXT:
        return extract_document(file), SourceFileStatus.PARSED, None
    if ext in FAB_EXT or (ext == ".zip" and is_gerber_zip(file.path)):
        res, summary = extract_gerber(file)
        return res, SourceFileStatus.PARSED, summary
    if ext == ".zip":
        msg = "A zip is only read when it holds Gerber files: unzip it and upload the files"
        return ExtractionResult(), SourceFileStatus.SKIPPED, msg
    if ext == ".pdf":
        if file.kind == "schematic":
            return (
                ExtractionResult(),
                SourceFileStatus.SKIPPED,
                "Schematic PDFs are not read yet",
            )
        # A component's pinout / ordering table is not the product's pin map or BOM.
        res, has_text = extract_pdf(
            file, allow_pins=not is_component, allow_bom=not is_component, max_pages=pdf_max_pages
        )
        if has_text and analysis is not None and analysis.type == "pages":
            res.extend(_from_transcript(file, analysis))
        if not has_text:
            if analysis is not None and analysis.type == "pages":
                n = len(analysis.pages)
                msg = f"Scanned: {n} page(s) transcribed by {analysis.model}"
                return _from_transcript(file, analysis), SourceFileStatus.AI_READ, msg
            return res, SourceFileStatus.PENDING_AI, "Scanned (no text layer): run Analyze images"
        return res, SourceFileStatus.PARSED, None
    if ext == ".xls":
        return (
            ExtractionResult(),
            SourceFileStatus.SKIPPED,
            "Old Excel format: open it and save as .xlsx, then upload again",
        )
    if ext == ".doc":
        msg = "Old Word format: open it and save as .docx, then upload again"
        return ExtractionResult(), SourceFileStatus.SKIPPED, msg
    return (
        ExtractionResult(),
        SourceFileStatus.SKIPPED,
        f"No extractor for {ext or 'this file'} yet",
    )


# ------------------------------------------------------------------ merge


def _sort_key(
    obs: Observation, category: str, overrides: Overrides | None
) -> tuple[bool, int, int, float]:
    # Model readings (vision, OCR) never outrank a parsed value, whatever the file kind.
    is_ai = obs.source.method in AI_METHODS
    method_rank = 0 if obs.source.method == Method.DETERMINISTIC else 1
    return (
        is_ai,
        rank(category, obs.source.file_kind, overrides),
        method_rank,
        -obs.source.confidence,
    )


def _merge_fields(
    raw: list[RawField], overrides: Overrides | None = None
) -> dict[str, ProfileField]:
    grouped: dict[str, list[RawField]] = defaultdict(list)
    for f in raw:
        grouped[f.key].append(f)

    fields: dict[str, ProfileField] = {}
    for key, items in grouped.items():
        first = items[0]
        rank_category = "component" if key.startswith("component.") else first.category
        observations = sorted(
            (
                Observation(
                    value=f.value,
                    display=f.display,
                    source=f.source,
                    conditions=f.conditions,
                    measurement_condition=parse_conditions(
                        f.source.raw_text + " " + (f.conditions or "")
                    ),
                )
                for f in items
            ),
            key=lambda o: _sort_key(o, rank_category, overrides),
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
        status = FieldStatus.CONFLICT if disagree else FieldStatus.EXTRACTED
        if disagree:
            names = sorted({o.source.file_name for o in disagree})
            note = f"{len(disagree)} other reading(s) disagree ({', '.join(names)})"
        elif all(o.source.method in AI_METHODS for o in unique):
            status = FieldStatus.AI_SUGGESTED
            names = sorted({o.source.file_name for o in unique})
            how = "Taken from a sentence or loose text in"
            if any(o.source.method != Method.SENTENCE for o in unique):
                how = "Read by the vision model from"
            note = f"{how} {', '.join(names)}: confirm at Gate 1"
        fields[key] = ProfileField(
            key=key,
            label=first.label,
            category=first.category,
            value=winner.value,
            display=winner.display,
            status=status,
            required=any(f.required for f in items),
            observations=unique,
            note=note,
            conditions=next(
                (
                    o.conditions
                    for o in [winner, *unique]
                    if o.conditions
                    and agree(winner.value, o.value)
                    # "24 V ±15%" agrees with "20-28 V", but its ±15% isn't about that range
                    and ("±" not in o.conditions or o.display == winner.display)
                ),
                None,
            ),
            measurement_condition=winner.measurement_condition,
        )
    return fields


def _dedupe_pins(
    pins: list[Pin], warnings: list[ExtractionWarning], overrides: Overrides | None = None
) -> list[Pin]:
    by_id: dict[tuple[str, str], list[Pin]] = defaultdict(list)
    for p in pins:
        by_id[(p.connector.upper(), p.pin.upper())].append(p)
    out = []
    for (conn, pin), group in by_id.items():
        group.sort(key=lambda p: rank("pins", p.source.file_kind, overrides))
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
    files: list[InputFile],
    on_file: Callable[[int, int, str], None] | None = None,
    precedence: Overrides | None = None,
    vision: dict[str, VisionAnalysis] | None = None,
    pdf_max_pages: int = 200,
    pdf_min_text_chars: int = 40,
) -> HardwareProfile:
    """on_file(index, total, name) is called before each file (progress reporting).
    precedence: per-project overrides of the source order, {category: [file kinds]}.
    vision: stored vision-model analyses by file id (str); only used if the file's
    SHA-256 still matches."""
    vision = vision or {}
    analyzed: list[tuple[InputFile, VisionAnalysis]] = []
    warnings: list[ExtractionWarning] = []
    sources: list[SourceFile] = []
    raw_fields: list[RawField] = []
    bom: list[BomLine] = []
    pins: list[Pin] = []

    # Pass 1: spreadsheets first, so BOM part numbers are known before reading datasheets.
    # PDFs last: by then the product's own model number is known too.
    def order(f: InputFile) -> tuple[int, str]:
        ext = f.path.suffix.lower()
        return (0 if ext in SPREADSHEET_EXT else 2 if ext == ".pdf" else 1, f.name)

    ordered = sorted(files, key=order)
    tables: list[KeptTable] = []
    mpns: list[str] = []
    for i, file in enumerate(ordered):
        classification = classify_content(file.path, file.kind, file.classification_origin)
        file = replace(file, kind=classification.kind)
        if on_file:
            on_file(i, len(ordered), file.name)
        role = "product"
        if file.path.suffix.lower() == ".pdf" and file.kind in {"datasheet", "existing_doc"}:
            mpn = component_for(file, mpns)
            if mpn is None:
                top = first_page_text(file.path)
                models = [f.display for f in raw_fields if f.key == "product.model"]
                if not any(_norm_pn(m) in _norm_pn(top) for m in models if len(m) >= 3):
                    mpn = component_in_text(top, mpns)
            if mpn:
                role = f"component:{mpn}"
        analysis = vision.get(str(file.file_id))
        if analysis is not None and analysis.sha256 != file.sha256:
            analysis = None
        if analysis is not None and analysis.type == "image" and file.kind in IMAGE_KINDS:
            analyzed.append((file, analysis))
        try:
            res, status, message = _extract(file, role, analysis, pdf_max_pages)
            if any(w.code == "unreadable_file" for w in res.warnings):
                status = SourceFileStatus.FAILED
        except Exception as exc:  # one bad file must not sink the whole profile
            res, status, message = ExtractionResult(), SourceFileStatus.FAILED, str(exc)[:300]
            warnings.append(
                ExtractionWarning(code="extractor_error", message=message, file_name=file.name)
            )

        if role.startswith("component:"):
            prefix = f"component.{_component_key(role.split(':', 1)[1])}."
            for f in res.fields:
                # "Operating temperature (RNAIA)": in a part's own datasheet the brackets
                # name the variant, so it is still the part's operating temperature.
                if f.key.startswith("spec.") and "(" in f.label:
                    fd = match_label(re.sub(r"\([^)]*\)", " ", f.label))
                    if fd is not None:
                        f.key, f.label = fd.key, fd.label
                f.key = prefix + f.key
                f.category = "component"
                f.required = False

        raw_fields += res.fields
        bom += res.bom
        pins += res.pins
        pictures = (
            count_pictures(file.path)
            if file.path.suffix.lower() in {".docx", ".docm", ".xlsx", ".xlsm"}
            else 0
        )
        if pictures:
            res.warn(
                "pictures_not_read",
                f"{pictures} picture(s) inside this file were NOT read. If one is a wiring "
                "diagram, add its connections as a table"
                " (Wire No., From, To, Colour) in Excel or Word.",
                file,
            )
        warnings += res.warnings
        tables += res.tables
        read = len(res.fields) + len(res.bom) + len(res.pins) + len(res.tables)
        if status == SourceFileStatus.SKIPPED:
            warnings.append(
                ExtractionWarning(
                    code="file_not_read",
                    message=f"{file.name} was NOT read. {message}",
                    file_name=file.name,
                )
            )
        elif status == SourceFileStatus.PARSED:
            if read == 0 and not any(w.code == "unreadable_file" for w in res.warnings):
                warnings.append(
                    ExtractionWarning(
                        code="nothing_found",
                        message=f"No values were found in {file.name}. Its text is still given "
                        "to the writer, but check it: its values are not in the facts.",
                        file_name=file.name,
                    )
                )
            message = message or f"{read} item(s) read"
        mpns += [b.mpn for b in res.bom if b.mpn]
        sources.append(
            SourceFile(
                classification_origin=classification.origin,
                classification_reason=classification.reason,
                file_id=file.file_id,
                name=file.name,
                kind=file.kind,
                sha256=file.sha256,
                status=status,
                role=role,
                message=message,
            )
        )

    pins = _dedupe_pins(pins, warnings, precedence)
    vision_fields, images, vision_warnings = apply_vision(analyzed, pins, bom, raw_fields)
    raw_fields += vision_fields
    warnings += vision_warnings

    fields = _merge_fields(raw_fields, precedence)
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

    _check_bom(bom, warnings)
    interfaces = derive_interfaces(pins)

    profile = HardwareProfile(
        generated_at=datetime.now(UTC),
        fields=dict(sorted(fields.items(), key=lambda kv: kv[0])),
        bom=bom,
        pins=pins,
        interfaces=interfaces,
        tables=tables,
        files=sources,
        images=images,
        warnings=warnings,
    )
    for source in profile.files:
        original = next(f for f in files if f.file_id == source.file_id)
        if original.path.suffix.lower() == ".pdf" and source.status not in {
            SourceFileStatus.FAILED,
            SourceFileStatus.SKIPPED,
        }:
            try:
                source.pages = classify_pdf_pages(original.path, pdf_min_text_chars, pdf_max_pages)
                analysis = vision.get(str(source.file_id))
                completed = (
                    {p.page for p in analysis.pages}
                    if (analysis and analysis.sha256 == source.sha256)
                    else set()
                )
                for page in source.pages:
                    if page["page"] in completed and page["status"] == "pending_ai":
                        page["status"] = "ai_read"
                if any(p["status"] == "pending_ai" for p in source.pages):
                    source.status = SourceFileStatus.PENDING_AI
                    profile.warnings.append(
                        ExtractionWarning(
                            code="pages_pending_ai",
                            file_name=source.name,
                            message="PDF pages need vision analysis; inspect page coverage",
                        )
                    )
            except Exception as exc:
                source.message = f"PDF page accounting failed: {type(exc).__name__}"
    for field in profile.fields.values():
        for observation in field.observations:
            observation.source.coordinates.update(normalize_locator(observation.source.locator))
    for item in [*profile.pins, *profile.bom, *profile.tables, *profile.interfaces]:
        item.source.coordinates.update(normalize_locator(item.source.locator))
    refresh_checks(profile)
    profile.stats = count_stats(profile)
    return profile
