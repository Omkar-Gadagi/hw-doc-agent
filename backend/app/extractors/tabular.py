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
            "ref designation",
            "reference designation",
            "circuit reference",
            "circuit ref",
            "component reference",
            "location",
            "part ref",
        ),
        "qty": (
            "qty",
            "quantity",
            "count",
            "qnty",
            "amount",
            "qty per board",
            "qty/board",
            "quantity per board",
            "qty per unit",
            "qty/unit",
            "qty reqd",
            "qty required",
            "quantity required",
            "nos",
            "no of parts",
        ),
        "value": ("value", "val", "part value", "comment"),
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
            "part no",
            "make part no",
            "make part number",
            "manufacturer part no",
            "manufacturer part",
            "manufacturer p/n",
            "mfr part no",
            "mfg part no",
            "mfr p/n",
            "mfg p/n",
            "oem part no",
            "oem part number",
            "p/n",
        ),
        "manufacturer": (
            "manufacturer",
            "mfr",
            "mfg",
            "manufacturer name",
            "mfr name",
            "mfg name",
            "vendor",
            "make",
            "brand",
        ),
        "footprint": (
            "footprint",
            "package",
            "case",
            "pcb footprint",
            "package type",
            "size",
            "case/package",
        ),
        "description": (
            "description",
            "desc",
            "part description",
            "item description",
            "component",
            "component description",
            "particulars",
            "part name",
            "component name",
            "material description",
        ),
        "dnp": ("dnp", "dni", "do not populate", "populate", "fitted", "mount", "install"),
    },
    "pins": {
        "connector": (
            "connector",
            "conn",
            "header",
            "port",
            "connector name",
            "connector no",
            "connector ref",
            "connector id",
            "terminal block",
        ),
        "pin": (
            "pin",
            "pin no",
            "pin number",
            "pin #",
            "#",
            "pin num",
            "contact",
            "terminal no",
            "terminal number",
            "terminal",
            "pin id",
            "position",
            "pins",
        ),
        "signal": (
            "signal",
            "signal name",
            "marking",
            "name",
            "net",
            "net name",
            "pin name",
            "label",
            "signal description",
            "pin function",
            "designation",
            "description",
            "function",
        ),
        "direction": ("direction", "dir", "type", "i/o", "io", "pin type"),
        "voltage": ("voltage", "level", "logic level", "voltage level", "v"),
        "function": ("function", "usage", "alt function", "purpose", "use"),
        "notes": ("notes", "note", "remark", "remarks", "comments", "comment", "description"),
    },
    "spec": {
        "parameter": (
            "parameter",
            "parameters",
            "parameter name",
            "particulars",
            "characteristics",
            "features",
            "specification",
            "specifications",
            "description",
            "setting",
            "spec",
            "characteristic",
            "item",
            "property",
            "feature",
            "attribute",
            "symbol",
        ),
        "value": (
            "value",
            "values",
            "rating",
            "ratings",
            "details",
            "spec value",
            "typical value",
            "specification",
            "specifications",
            "spec",
            "default value",
            "default",
            "default setting",
            "factory value",
            "factory default",
            "factory setting",
            "specified value",
            "requirement",
            "limit",
            "limits",
        ),
        "min": ("min", "minimum", "min."),
        "typ": ("typ", "typical", "typ.", "nom", "nominal"),
        "max": ("max", "maximum", "max."),
        "unit": ("unit", "units", "uom", "unit of measure", "unit of measurement"),
        "range": ("range", "allowed range", "valid range", "supported values", "options"),
        "notes": (
            "conditions",
            "condition",
            "test conditions",
            "notes",
            "note",
            "remarks",
            "remark",
            "comment",
            "comments",
        ),
    },
    "requirements": {
        "id": ("req id", "requirement id", "req no", "requirement no", "req", "req#", "id"),
        "text": (
            "requirement",
            "requirements",
            "requirement description",
            "description",
            "requirement statement",
            "functional requirement",
        ),
    },
    "wiring": {
        "from": ("from", "source", "start", "from connector", "from terminal", "origin"),
        "to": ("to", "destination", "end", "to connector", "to terminal", "target"),
    },
    "indicators": {
        "name": ("led", "led name", "indicator", "indication", "lamp"),
        "colour": ("colour", "color", "led colour", "led color"),
        "state": (
            "state",
            "status",
            "led status",
            "led state",
            "condition",
            "pattern",
            "behaviour",
            "behavior",
        ),
        "meaning": (
            "meaning",
            "description",
            "function",
            "indication",
            "indicates",
            "purpose",
            "remarks",
        ),
    },
    "controls": {
        "name": (
            "button",
            "switch",
            "push button",
            "key",
            "jumper",
            "dip switch",
            "control",
            "switch position",
        ),
        "state": ("operation", "position", "setting", "state", "press", "duration", "status"),
        "meaning": ("action", "function", "meaning", "result", "effect", "description", "purpose"),
    },
}

# Columns a table must have to count as that kind
REQUIRED: dict[str, tuple[tuple[str, ...], ...]] = {
    "bom": (("refs", "mpn"), ("qty", "value", "refs")),
    "pins": (("pin",), ("signal",)),
    "spec": (("parameter",), ("value", "min", "typ", "max")),
    "requirements": (("id",), ("text",)),
    "wiring": (("from",), ("to",)),
    "indicators": (("name",), ("meaning",)),
    "controls": (("name",), ("meaning",)),
}


@dataclass
class Table:
    name: str
    rows: list[list[str]]
    locator_prefix: str  # "sheet=BOM" / "page=3;table=1" / "csv"
    title: str = ""  # the heading or line just above it: "J1 - Power connector"
    offset: int = 0  # rows of the original table that come before rows[0]


@dataclass
class Header:
    kind: str
    row_index: int
    columns: dict[str, int]  # logical column -> index


def _norm(text: str) -> str:
    t = re.sub(r"[_\-:]+", " ", text.lower()).replace("*", "").replace(".", " ")
    return re.sub(r"\s*/\s*", "/", " ".join(t.split()))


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
        for kind in HEADER_ALIASES:
            cols = _match_columns(row, kind)
            if not _valid(kind, cols):
                continue
            # More recognized columns first, then the earlier row. A spec table's generic
            # words ("description", "value") must not beat a more specific kind.
            score = len(cols) * 10 - i + (0 if kind == "spec" else 1)
            if score > best_score:
                best, best_score = Header(kind, i, cols), score
    return best


_SUB = {a for k in ("min", "typ", "max", "unit") for a in HEADER_ALIASES["spec"][k]}


def join_split_headers(rows: list[list[str]]) -> list[list[str]]:
    """A heading over two rows ("Specification" above "Min | Typ | Max") becomes one row.
    The second row is left blank, so row numbers still point at the source."""
    out = [list(r) for r in rows]
    for i in range(len(out) - 1):
        top, sub = out[i], out[i + 1]
        filled = [c for c in sub if c]
        hits = sum(_norm(re.sub(r"[(\[].*?[)\]]", "", c)) in _SUB for c in filled)
        repeated = all(
            _norm(re.sub(r"[(\[].*?[)\]]", "", s)) in _SUB or s == t
            for t, s in zip(top, sub, strict=False)
            if s
        )
        if hits >= 2 and repeated and any(top):
            out[i] = [s or t for t, s in zip(top, sub, strict=False)]
            out[i + 1] = [""] * len(sub)
    return out


def split_at_headers(table: Table) -> list[Table]:
    """One sheet often holds several tables under each other. Cut it where a new header row
    starts, so each part is read with its own columns."""
    table.rows = join_split_headers(table.rows)
    starts = []
    for i, row in enumerate(table.rows):
        for kind in HEADER_ALIASES:
            cols = _match_columns(row, kind)
            # All filled cells short: a header, not a data row that happens to match.
            if _valid(kind, cols) and all(len(c) <= 40 for c in row) and not _has_numbers(row):
                starts.append(i)
                break
    if not starts:
        return [table]
    parts = []
    if starts[0] > 0:  # title block above the first table
        parts.append(_part(table, 0, starts[0]))
    for a, b in zip(starts, [*starts[1:], len(table.rows)], strict=True):
        parts.append(_part(table, a, b))
    return parts


def _part(table: Table, a: int, b: int) -> Table:
    title = table.title
    for i in range(a - 1, max(-1, a - 4), -1):  # a lone cell above the header names the table
        filled = [c for c in table.rows[i] if c]
        if len(filled) == 1:
            title = filled[0]
            break
        if filled:
            break
    return Table(table.name, table.rows[a:b], table.locator_prefix, title, table.offset + a)


def _has_numbers(row: list[str]) -> bool:
    return sum(bool(re.fullmatch(r"[-+±]?\d+(?:[.,]\d+)?", c)) for c in row) > 0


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

    wb = load_workbook(path, read_only=False, data_only=True)
    tables = []
    try:
        for ws in wb.worksheets:
            rows = [[cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            from app.extractors.table_layout import resolve_merged_headers

            rows = resolve_merged_headers(ws, rows)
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
