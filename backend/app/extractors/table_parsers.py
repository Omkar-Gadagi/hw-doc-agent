"""Parsers for recognized tables: BOM lines, pins, spec rows, and 2-column key/value tables."""

import re

from app.extractors.base import ExtractionResult, InputFile
from app.extractors.fields import make_field
from app.extractors.tabular import Header, Table, find_header, get, header_units
from app.profile.schema import BomLine, Method, Pin
from app.profile.units import parse_measure

_TRUTHY = {"x", "yes", "y", "true", "1", "dnp", "dni", "not fitted", "no fit", "nf"}
_FALSY_FITTED = {"no", "n", "false", "0", "dnp", "dni", "not fitted"}


def _loc(table: Table, row_idx: int) -> str:
    return f"{table.locator_prefix};row={row_idx + 1}"


def _raw(row: list[str]) -> str:
    return " | ".join(c for c in row if c)


# ---------------------------------------------------------------- BOM


def expand_refs(text: str) -> list[str]:
    """'R1, R3-R5 C2' -> ['R1', 'R3', 'R4', 'R5', 'C2']"""
    refs: list[str] = []
    for tok in re.split(r"[,;\s]+", text.strip()):
        if not tok:
            continue
        m = re.fullmatch(r"([A-Za-z]+)(\d+)\s*[-–]\s*(?:([A-Za-z]+))?(\d+)", tok)
        if m and (m.group(3) in (None, m.group(1))) and int(m.group(4)) >= int(m.group(2)):
            lo, hi = int(m.group(2)), int(m.group(4))
            if hi - lo <= 500:
                refs.extend(f"{m.group(1)}{n}" for n in range(lo, hi + 1))
                continue
        refs.append(tok)
    return refs


def parse_bom(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    cols = header.columns
    dnp_col_name = _norm_header(table.rows[header.row_index], cols.get("dnp"))
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        if not any(row):
            continue
        refs_text = get(row, cols, "refs")
        mpn = get(row, cols, "mpn") or None
        value = get(row, cols, "value") or None
        if not refs_text and not mpn:
            continue
        if refs_text.lower() in {"total", "totals", "sum"}:
            continue
        refs = expand_refs(refs_text)
        qty_text = get(row, cols, "qty")
        try:
            qty = int(float(qty_text)) if qty_text else len(refs)
        except ValueError:
            qty = len(refs)
            res.warn("bom_bad_qty", f"Quantity '{qty_text}' is not a number", file, _loc(table, i))
        if refs and qty != len(refs):
            res.warn(
                "bom_qty_mismatch",
                f"Quantity {qty} but {len(refs)} reference(s) listed: {refs_text}",
                file,
                _loc(table, i),
            )
        dnp_cell = get(row, cols, "dnp").strip().lower()
        if dnp_col_name in {"populate", "fitted", "mount", "install"}:
            dnp = dnp_cell in _FALSY_FITTED
        else:
            dnp = dnp_cell in _TRUTHY
        if value and value.strip().upper() in {"DNP", "DNI", "NF"}:
            dnp = True
        res.bom.append(
            BomLine(
                refs=refs,
                quantity=qty,
                value=value,
                mpn=mpn,
                manufacturer=get(row, cols, "manufacturer") or None,
                footprint=get(row, cols, "footprint") or None,
                description=get(row, cols, "description") or None,
                dnp=dnp,
                source=file.prov(_loc(table, i), _raw(row)),
            )
        )


def _norm_header(row: list[str], idx: int | None) -> str:
    if idx is None or idx >= len(row):
        return ""
    return " ".join(row[idx].lower().split())


# ---------------------------------------------------------------- pins

_DIRECTIONS = {
    "in": "in",
    "input": "in",
    "i": "in",
    "di": "in",
    "out": "out",
    "output": "out",
    "o": "out",
    "do": "out",
    "io": "bidir",
    "i/o": "bidir",
    "bidir": "bidir",
    "bidirectional": "bidir",
    "inout": "bidir",
    "in/out": "bidir",
    "b": "bidir",
    "pwr": "power",
    "power": "power",
    "supply": "power",
    "p": "power",
    "power in": "power",
    "power out": "power",
    "gnd": "ground",
    "ground": "ground",
    "g": "ground",
    "nc": "nc",
    "n/c": "nc",
    "not connected": "nc",
    "-": "nc",
    "analog": "analog",
    "ai": "analog",
    "ao": "analog",
    "adc": "analog",
    "a": "analog",
}
_GROUND = re.compile(r"^(GND|AGND|DGND|PGND|VSS|0V|GROUND|COM|SHIELD|SHLD|EARTH|PE)\b", re.I)
_POWER = re.compile(r"^(\+?\d+V\d*|\d+V\d+|VIN|VCC|VDD|VBAT|VBUS|V\+|VSYS|VOUT|PWR|\+?VS)\b", re.I)
_CONN_IN_PIN = re.compile(r"^([A-Za-z]{1,4}\d{1,3})\s*[.\-:/]\s*(\w+)$")
_CONN_NAME = re.compile(r"^(J|P|CN|X|CON|H|TB|JP)\d+", re.I)


def infer_direction(signal: str) -> str:
    if _GROUND.match(signal):
        return "ground"
    if _POWER.match(signal):
        return "power"
    if signal.upper() in {"NC", "N/C", "N.C."}:
        return "nc"
    return "unknown"


def parse_pins(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    cols = header.columns
    units = header_units(table, header)
    default_conn = table.name if _CONN_NAME.match(table.name) else None
    last_conn: str | None = None
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        pin = get(row, cols, "pin")
        signal = get(row, cols, "signal")
        if not pin or not signal:
            if get(row, cols, "connector"):
                last_conn = get(row, cols, "connector")  # section row naming a connector
            continue
        conn = get(row, cols, "connector")
        m = _CONN_IN_PIN.match(pin)
        if not conn and m:
            conn, pin = m.group(1), m.group(2)
        if conn:
            last_conn = conn
        conn = conn or last_conn or default_conn or "—"

        dir_text = get(row, cols, "direction").strip().lower()
        direction = _DIRECTIONS.get(dir_text) or infer_direction(signal)
        volt_text = get(row, cols, "voltage")
        voltage = (
            parse_measure(volt_text, dimension="voltage", default_unit=units.get("voltage", "V"))
            if volt_text
            else None
        )
        res.pins.append(
            Pin(
                connector=conn,
                pin=pin,
                signal=signal,
                direction=direction,  # type: ignore[arg-type]
                voltage=voltage,
                function=get(row, cols, "function") or None,
                notes=get(row, cols, "notes") or None,
                source=file.prov(_loc(table, i), _raw(row)),
            )
        )


# ---------------------------------------------------------------- specs


def parse_specs(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    cols = header.columns
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        label = get(row, cols, "parameter")
        if not label:
            continue
        unit = get(row, cols, "unit") or None
        value = get(row, cols, "value")
        f = make_field(
            file,
            label,
            value,
            _loc(table, i),
            unit_hint=unit,
            raw=_raw(row),
            min_text=get(row, cols, "min") or None,
            typ_text=get(row, cols, "typ") or None,
            max_text=get(row, cols, "max") or None,
            conditions=get(row, cols, "notes") or None,
        )
        if f:
            res.fields.append(f)


def parse_key_values(
    file: InputFile,
    table: Table,
    res: ExtractionResult,
    *,
    catalog_only: bool,
    method: Method = Method.DETERMINISTIC,
) -> int:
    """Tables with no header: 'Input voltage | 9-36 V' (optionally a 3rd unit column)."""
    found = 0
    for i, row in enumerate(table.rows):
        cells = [c for c in row if c]
        if len(cells) < 2 or len(cells) > 4:
            continue
        label, value = cells[0], cells[1]
        unit = cells[2] if len(cells) >= 3 and len(cells[2]) <= 8 else None
        f = make_field(
            file,
            label,
            value,
            _loc(table, i),
            unit_hint=unit,
            catalog_only=catalog_only,
            raw=_raw(row),
            method=method,
        )
        if f:
            res.fields.append(f)
            found += 1
    return found


def parse_table(
    file: InputFile,
    table: Table,
    res: ExtractionResult,
    *,
    allow_pins: bool = True,
    allow_bom: bool = True,
    kv_fallback: bool = True,
    kv_catalog_only: bool = True,
    method: Method = Method.DETERMINISTIC,
) -> str | None:
    """Recognize a table and parse it. Returns the kind parsed, or None."""
    header = find_header(table)
    if header is not None:
        if header.kind == "bom" and allow_bom:
            parse_bom(file, table, header, res)
            return "bom"
        if header.kind == "pins" and allow_pins:
            parse_pins(file, table, header, res)
            return "pins"
        if header.kind == "spec":
            parse_specs(file, table, header, res)
            return "spec"
        return None
    if kv_fallback and parse_key_values(
        file, table, res, catalog_only=kv_catalog_only, method=method
    ):
        return "key_value"
    return None
