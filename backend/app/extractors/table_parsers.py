"""Parsers for recognized tables: BOM lines, pins, spec rows, and 2-column key/value tables."""

import re

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.extractors.fields import make_field
from app.extractors.sentences import extract_sentences
from app.extractors.tabular import Header, Table, find_header, get, header_units, split_at_headers
from app.extractors.text_patterns import is_quantity
from app.profile.catalog import is_known_unit, match_label, slug
from app.profile.schema import BomLine, KeptTable, Method, Pin
from app.profile.units import parse_measure

_TRUTHY = {"x", "yes", "y", "true", "1", "dnp", "dni", "not fitted", "no fit", "nf"}
_FALSY_FITTED = {"no", "n", "false", "0", "dnp", "dni", "not fitted"}


def _loc(table: Table, row_idx: int) -> str:
    locator = f"{table.locator_prefix};row={table.offset + row_idx + 1}"
    if table.locator_prefix.startswith("sheet="):
        from openpyxl.utils import get_column_letter

        row = table.offset + row_idx + 1
        width = max(len(table.rows[row_idx]), 1)
        locator += f";cells=A{row}:{get_column_letter(width)}{row}"
    return locator


def _raw(row: list[str]) -> str:
    return " | ".join(c for c in row if c)


# ---------------------------------------------------------------- BOM


def expand_refs(text: str) -> list[str]:
    """'R1, R3-R5 C2' -> ['R1', 'R3', 'R4', 'R5', 'C2']; 'C1 to C4' and 'K1 & K2' too."""
    refs: list[str] = []
    text = re.sub(r"(?<=\d)\s*(?:\bto\b|~|\.\.+|…|[-–])\s*(?=[A-Za-z]*\d)", "-", text, flags=re.I)
    text = re.sub(r"\s*(?:&|\band\b|\+|/)\s*(?=[A-Za-z]+\d)", ",", text, flags=re.I)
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
        if any(re.match(r"(?:grand\s+)?(?:sub)?totals?\b|sum\b", c, re.I) for c in row if c):
            continue
        if not refs_text and not get(row, cols, "qty"):
            continue  # a section heading or note inside the BOM
        refs = expand_refs(refs_text)
        qty_text = get(row, cols, "qty")
        try:
            qty = int(float(qty_text)) if qty_text else len(refs)
        except ValueError:
            qty = len(refs)
            res.warn("bom_bad_qty", f"Quantity '{qty_text}' is not a number", file, _loc(table, i))
        if refs and qty_text and qty != len(refs):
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
_GROUND = re.compile(
    r"^(GND|AGND|DGND|PGND|VSS|0V|GROUND|COM|SHIELD|SHLD|EARTH|PE)\b|[_ ]GND$|^GND[_ ]", re.I
)
_POWER = re.compile(
    r"^(\+?\d+V\d*|\d+V\d+|VIN|VCC|VDD|VBAT|VBUS|V\+|VSYS|VOUT|PWR|\+?VS)(?:\b|_)", re.I
)
_CONN_IN_PIN = re.compile(r"^([A-Za-z]{1,4}\d{1,3})\s*[.\-:/]\s*(\w+)$")
_CONN_NAME = re.compile(r"^(J|P|CN|X|CON|H|TB|JP)\d+", re.I)
_CONN_IN_TITLE = re.compile(r"\b(?:J|P|CN|X|CON|TB|JP|H)-?\d{1,3}[A-Z]?\b")


def connector_in(title: str) -> str | None:
    """The connector a heading names ("J1 – Power Input Connector"), if it names just one."""
    found = list(dict.fromkeys(_CONN_IN_TITLE.findall(title)))
    return found[0] if len(found) == 1 else None


def infer_direction(signal: str) -> str:
    if _GROUND.search(signal):
        return "ground"
    if _POWER.match(signal):
        return "power"
    if signal.upper() in {"NC", "N/C", "N.C."}:
        return "nc"
    return "unknown"


def parse_pins(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    cols = header.columns
    units = header_units(table, header)
    default_conn = table.name if _CONN_NAME.match(table.name) else connector_in(table.title)
    default_conn = default_conn or connector_in(table.name)
    last_conn: str | None = None
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        pin = get(row, cols, "pin")
        signal = get(row, cols, "signal")
        if not pin or not signal:
            if get(row, cols, "connector"):
                last_conn = get(row, cols, "connector")  # section row naming a connector
            elif len({c for c in row if c}) == 1 and (named := connector_in(_raw(row))):
                last_conn = named  # merged heading row: "J2 - CAN connector"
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
    is_default = bool(
        re.search(r"default|factory", _norm_header(table.rows[header.row_index], cols.get("value")))
    )
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        label = get(row, cols, "parameter")
        if not label or len({c for c in row if c}) == 1:
            continue  # blank, or a merged section heading ("A. Power")
        notes = get(row, cols, "notes")
        if allowed := get(row, cols, "range"):
            unit_text = get(row, cols, "unit")
            notes = "; ".join(x for x in (f"range {allowed} {unit_text}".strip(), notes) if x)
        unit = get(row, cols, "unit") or None
        value = get(row, cols, "value")
        # Values under columns with no heading: taking only the first could be wrong
        # ("0 | 25 | 55" is not 0), so the row is kept in words.
        head = table.rows[header.row_index]
        after = cols.get("value", len(row))
        extra = [c for j, c in enumerate(row) if c and j > after and not head[j]]
        if extra:
            value = " / ".join(x for x in (value, *extra) if x)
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
            conditions=notes or None,
        )
        if f:
            res.fields.append(f)
            if is_default:
                # A table of configurable parameters: its value is the factory setting.
                rng = f"{allowed} {unit or ''}".strip() if allowed else None
                key = f"firmware.setting.{slug(label)}"
                res.fields.append(
                    RawField(key, f.label if f.key.startswith("spec.") else label, "setting",
                             f.value, f.display, f.source, conditions=rng)
                )  # fmt: skip
                if f.key.startswith("spec."):
                    res.fields.remove(f)


def parse_states(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    """LED and button tables: one fact per part, worded as the file words it.
    'RUN | Green | Blinking at 1 Hz | Normal operation' -> RUN LED (green): ..."""
    cols, word = header.columns, "LED" if header.kind == "indicators" else ""
    if not word:
        head = table.rows[header.row_index][cols["name"]].lower()
        word = "button" if "button" in head or head == "key" else ""
    said: dict[str, list[str]] = {}
    first: dict[str, tuple[int, str]] = {}
    name = colour = ""
    for i in range(header.row_index + 1, len(table.rows)):
        row = table.rows[i]
        name = get(row, cols, "name") or name
        colour = get(row, cols, "colour") or (colour if not get(row, cols, "name") else "")
        meaning = get(row, cols, "meaning")
        if not name or not meaning or len({c for c in row if c}) == 1:
            continue
        label = name if not word or word.lower() in name.lower() else f"{name} {word}"
        if colour:
            label += f" ({colour.lower()})"
        state = get(row, cols, "state")
        said.setdefault(label, []).append(f"{state}: {meaning}" if state else meaning)
        first.setdefault(label, (i, _raw(row)))
    for label, parts in said.items():
        i, raw = first[label]
        text = "; ".join(parts)
        res.fields.append(
            RawField(
                f"spec.{slug(label)}", label, "other", text, text, file.prov(_loc(table, i), raw)
            )
        )


def keep_table(file: InputFile, table: Table, header: Header, res: ExtractionResult) -> None:
    """Keep a table as written (a wiring list), to print in documents unchanged."""
    head = table.rows[header.row_index]
    use = [i for i, c in enumerate(head) if c]
    rows = [[r[i] if i < len(r) else "" for i in use] for r in table.rows[header.row_index + 1 :]]
    rows = [r for r in rows if sum(bool(c) for c in r) > 1]
    if rows:
        res.tables.append(
            KeptTable(
                kind=header.kind,
                title=table.title or table.name,
                columns=[head[i] for i in use],
                rows=rows,
                source=file.prov(_loc(table, header.row_index), _raw(head)),
            )
        )


def parse_key_values(
    file: InputFile,
    table: Table,
    res: ExtractionResult,
    *,
    catalog_only: bool,
    keep_unknown: bool = False,
    method: Method = Method.DETERMINISTIC,
) -> int:
    """Tables with no header: 'Input voltage | 9-36 V' (optionally a 3rd unit column)."""
    found = 0
    for i, row in enumerate(table.rows):
        cells = [c.strip(" :") for c in row if c.strip(" :")]
        if len(cells) < 2 or len(cells) > 4:
            continue
        if re.fullmatch(r"\d+[.)]?|[a-z][.)]", cells[0], re.I) and len(cells) >= 3:
            cells = cells[1:]  # a serial-number column
        known_only = False
        if len(cells) == 4 and match_label(cells[2]):  # "Model | X | Weight | Y" side by side
            pairs = [(cells[0], cells[1], None), (cells[2], cells[3], None)]
        else:
            unit = cells[2] if len(cells) >= 3 and is_known_unit(cells[2]) else None
            pairs = [(cells[0], cells[1], unit)]
            # A third column that isn't a unit: a table whose columns I don't know. Only
            # values of known fields are safe to take from it.
            known_only = len(cells) >= 3 and unit is None
        for label, value, unit in pairs:
            if len(label) > 60 or not re.search(r"[A-Za-z]", label):
                continue
            f = make_field(
                file,
                label,
                value,
                _loc(table, i),
                unit_hint=unit,
                catalog_only=known_only
                or (catalog_only and not (keep_unknown and is_quantity(value))),
                raw=_raw(row),
                method=method,
            )
            if f:
                res.fields.append(f)
                found += 1
    return found


def parse_tables(file: InputFile, table: Table, res: ExtractionResult, **how) -> list[str]:
    """parse_table for every table found in one sheet or block. Returns the kinds read; a
    part that isn't recognized is reported, so nothing is dropped without a word."""
    kinds = []
    for part in split_at_headers(table):
        kind = parse_table(file, part, res, **how)
        if kind:
            kinds.append(kind)
        elif (
            how.get("allow_pins", True)
            and sum(1 for r in part.rows if sum(bool(c) for c in r) > 1) >= 2
        ):
            name = part.title or part.name
            res.warn(
                "unrecognized_table",
                f"The table '{name[:80]}' was not turned into facts (its columns are not ones "
                "I know). Its text is still given to the writer.",
                file,
                part.locator_prefix,
            )
    return kinds


def parse_table(
    file: InputFile,
    table: Table,
    res: ExtractionResult,
    *,
    allow_pins: bool = True,
    allow_bom: bool = True,
    kv_fallback: bool = True,
    kv_catalog_only: bool = True,
    keep_unknown: bool = False,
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
        if header.kind in ("indicators", "controls"):
            parse_states(file, table, header, res)
            return header.kind
        if header.kind in ("wiring", "requirements"):
            keep_table(file, table, header, res)
            if header.kind == "requirements":
                for i in range(header.row_index + 1, len(table.rows)):
                    text = get(table.rows[i], header.columns, "text")
                    extract_sentences(file, text, res, _loc(table, i))
            return header.kind
        if header.kind == "spec":
            parse_specs(file, table, header, res)
            return "spec"
        return None
    if kv_fallback and parse_key_values(
        file, table, res, catalog_only=kv_catalog_only, keep_unknown=keep_unknown, method=method
    ):
        return "key_value"
    return None
