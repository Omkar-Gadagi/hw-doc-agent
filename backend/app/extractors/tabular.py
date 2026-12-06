"""Read CSV / XLSX into tables and recognize what each table is (BOM, pin map, spec table)
from its header row. Content wins over the file's declared kind."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from app.extractors.base import cell

HEADER_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "bom": {
        "refs": (
            "reference",
            "references",
            "ref",
            "refs",
            "ref des",
            "refdes",
            "designator",
            "designators",
            "part reference",
            "reference designator",
            "ref designator",
        ),
        "qty": ("qty", "quantity", "count", "qnty", "amount"),
        "value": ("value", "val", "part value"),
        "mpn": (
            "mpn",
            "manufacturer part number",
            "mfr part number",
            "mfr part",
            "mfr pn",
            "mfg part number",
            "mfg pn",
            "part number",
            "manufacturer pn",
            "pn",
        ),
        "manufacturer": ("manufacturer", "mfr", "mfg", "manufacturer name", "vendor", "make"),
        "footprint": ("footprint", "package", "case", "pcb footprint"),
        "description": ("description", "desc", "comment", "part description"),
        "dnp": ("dnp", "dni", "do not populate", "populate", "fitted", "mount", "install"),
    },
    "pins": {
        "connector": ("connector", "conn", "header", "port", "connector name", "terminal"),
        "pin": ("pin", "pin no", "pin number", "pin #", "#", "pin no.", "pin num", "contact"),
        "signal": ("signal", "signal name", "name", "net", "net name", "pin name", "label"),
        "direction": ("direction", "dir", "type", "i/o", "io", "pin type"),
        "voltage": ("voltage", "level", "logic level", "voltage level", "v"),
        "function": ("function", "usage", "alt function", "purpose"),
        "notes": ("notes", "note", "remark", "remarks", "comments", "comment", "description"),
    },
    "spec": {
        "parameter": (
            "parameter",
            "specification",
            "spec",
            "characteristic",
            "item",
            "property",
            "feature",
            "attribute",
            "symbol",
        ),
        "value": ("value", "values", "rating", "details", "spec value", "typical value"),
        "min": ("min", "minimum", "min."),
        "typ": ("typ", "typical", "typ.", "nom", "nominal"),
        "max": ("max", "maximum", "max."),
        "unit": ("unit", "units", "uom"),
        "notes": ("conditions", "condition", "test conditions", "notes", "note", "remarks"),
    },
}

# Columns a table must have to count as that kind
REQUIRED: dict[str, tuple[tuple[str, ...], ...]] = {
    "bom": (("refs",), ("qty", "mpn", "value")),
    "pins": (("pin",), ("signal",)),
    "spec": (("parameter",), ("value", "min", "typ", "max")),
}


@dataclass
class Table:
    name: str
    rows: list[list[str]]
    locator_prefix: str  # "sheet=BOM" / "page=3;table=1" / "csv"


@dataclass
class Header:
    kind: str
    row_index: int
    columns: dict[str, int]  # logical column -> index


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[_\-:]+", " ", text.lower()).replace("*", "").split())


def _match_columns(row: list[str], kind: str) -> dict[str, int]:
    cols: dict[str, int] = {}
    aliases = HEADER_ALIASES[kind]
    for idx, raw in enumerate(row):
        h = _norm(raw)
        h_no_unit = re.sub(r"\s*[(\[].*?[)\]]", "", h).strip()
        if not h:
            continue
        for logical, names in aliases.items():
            if logical in cols:
                continue
            if h in names or h_no_unit in names:
                cols[logical] = idx
                break
    return cols


def _valid(kind: str, cols: dict[str, int]) -> bool:
    return all(any(c in cols for c in group) for group in REQUIRED[kind])


def find_header(table: Table, max_scan: int = 25) -> Header | None:
    best: Header | None = None
    best_score = 0
    for i, row in enumerate(table.rows[:max_scan]):
        for kind in ("bom", "pins", "spec"):
            cols = _match_columns(row, kind)
            if not _valid(kind, cols):
                continue
            score = len(cols) * 10 - i  # more recognized columns, earlier row
            if score > best_score:
                best, best_score = Header(kind, i, cols), score
    return best


def header_units(table: Table, header: Header) -> dict[str, str]:
    """Units written in header cells, e.g. 'Voltage (V)' -> {'voltage': 'V'}."""
    out: dict[str, str] = {}
    row = table.rows[header.row_index]
    for logical, idx in header.columns.items():
        m = re.search(r"[(\[]([^)\]]{1,10})[)\]]", row[idx] if idx < len(row) else "")
        if m:
            out[logical] = m.group(1).strip()
    return out


def read_tables(path: Path) -> list[Table]:
    ext = path.suffix.lower()
    if ext in {".csv", ".tsv"}:
        return [_read_csv(path, "\t" if ext == ".tsv" else None)]
    if ext in {".xlsx", ".xlsm"}:
        return _read_xlsx(path)
    raise ValueError(f"Unsupported spreadsheet format: {ext} (save as .xlsx or .csv)")


def _read_csv(path: Path, delimiter: str | None) -> Table:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    rows = [[cell(c) for c in r] for r in csv.reader(text.splitlines(), delimiter=delimiter)]
    return Table(name=path.name, rows=rows, locator_prefix="csv")


def _read_xlsx(path: Path) -> list[Table]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    tables = []
    try:
        for ws in wb.worksheets:
            rows = [[cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            while rows and not any(rows[-1]):
                rows.pop()
            if rows:
                tables.append(Table(name=ws.title, rows=rows, locator_prefix=f"sheet={ws.title}"))
    finally:
        wb.close()
    return tables


def get(row: list[str], cols: dict[str, int], name: str) -> str:
    idx = cols.get(name)
    if idx is None or idx >= len(row):
        return ""
    return row[idx]
