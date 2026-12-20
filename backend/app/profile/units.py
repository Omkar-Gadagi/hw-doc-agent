"""Parse engineering values ("9–36 VDC", "-40 to +85 °C", "±15 kV", "max 2 W") into Measures
in canonical units, using pint for conversions."""

import re
from functools import lru_cache

import pint

from app.profile.reading import read_value
from app.profile.schema import Measure

# dimension name -> canonical unit
CANONICAL: dict[str, str] = {
    "voltage": "V",
    "current": "A",
    "power": "W",
    "temperature": "degC",
    "length": "mm",
    "mass": "g",
    "frequency": "Hz",
    "data_rate": "bps",
    "percent": "%",
    "resistance": "ohm",
}

# Whole-string unit spellings -> pint spellings (matched case-insensitively)
_UNIT_ALIASES: dict[str, str] = {
    "°c": "degC",
    "ºc": "degC",
    "℃": "degC",
    "degc": "degC",
    "deg c": "degC",
    "°f": "degF",
    "vdc": "V",
    "vac": "V",
    "v dc": "V",
    "v ac": "V",
    "vpp": "V",
    "kbit/s": "kbps",
    "mbit/s": "Mbps",
    "bit/s": "bps",
    "bd": "baud",
    "%rh": "%RH",
    "% rh": "%RH",
    "rh": "%RH",
}

# SI prefixes are case-sensitive (mV vs MV), so only these exact spellings are fixed up.
_CASE_SENSITIVE: dict[str, str] = {"Mbps": "Mbps", "MHz": "MHz", "kHz": "kHz", "KB": "kB"}


@lru_cache
def ureg() -> pint.UnitRegistry:
    return pint.UnitRegistry(autoconvert_offset_to_baseunit=True)


def clean_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    u = unit.strip().strip("()[]").strip()
    u = re.sub(r"°\s+", "°", u)
    if not u:
        return None
    if u in _CASE_SENSITIVE:
        return _CASE_SENSITIVE[u]
    if u.lower() in _UNIT_ALIASES:
        return _UNIT_ALIASES[u.lower()]
    return u.replace("µ", "u").replace("μ", "u").replace("Ω", "ohm")


def to_canonical(value: float, unit: str | None, dimension: str | None) -> tuple[float, str | None]:
    """Convert value+unit into the dimension's canonical unit. Unknown units pass through."""
    canonical = CANONICAL.get(dimension or "")
    u = clean_unit(unit)
    if canonical is None:
        return value, u
    if canonical == "%":
        return value, ("%RH" if u == "%RH" else "%")  # relative humidity keeps its name
    if u is None:
        return value, canonical
    try:
        q = ureg().Quantity(value, u).to(canonical)
    except (pint.errors.PintError, AttributeError, TypeError, ValueError, AssertionError):
        return value, u
    return float(q.magnitude), canonical


def in_dimension(unit: str, dimension: str) -> bool:
    """Is this a unit of that kind ("mA" of current)? Words after a number are not."""
    canonical = CANONICAL.get(dimension)
    u = clean_unit(unit)
    if canonical is None or u is None:
        return False
    if canonical == "%":
        return u in {"%", "%RH"}
    if dimension == "data_rate" and u in {"Hz", "kHz", "MHz"}:
        return False
    try:
        ureg().Quantity(1.0, u).to(canonical)
    except Exception:  # pint raises many kinds for text that is not a unit
        return False
    return True


def parse_measure(
    text: str, *, dimension: str | None = None, default_unit: str | None = None
) -> Measure | None:
    """Parse free text into a Measure, or None when it holds no value of this kind or is
    ambiguous (see app.profile.reading)."""
    return read_value(text, dimension=dimension, default_unit=default_unit).measure


def measure_from_columns(
    min_text: str | None,
    typ_text: str | None,
    max_text: str | None,
    unit: str | None,
    dimension: str | None,
) -> Measure | None:
    """Spec tables with separate Min / Typ / Max columns."""

    blank = {"", "-", "–", "—", "--", "---", "n/a", "na", "nil"}
    units: list[str | None] = []

    def one(t: str | None, pick: str) -> float | None:
        if t is None or str(t).strip().lower() in blank:
            return None
        m = parse_measure(str(t), dimension=dimension, default_unit=unit)
        found = [] if m is None else [x for x in (m.min, m.typ, m.max) if x is not None]
        if m is None or (len(found) > 1 and not (m.min == -(m.max or 0.0) and m.typ is None)):
            raise ValueError(t)  # a cell we don't understand: the caller keeps the words
        units.append(m.unit)
        return min(found) if pick == "min" else max(found)

    try:
        lo, typ, hi = one(min_text, "min"), one(typ_text, "typ"), one(max_text, "max")
    except ValueError:
        return None
    if lo is None and typ is None and hi is None:
        return None
    if len(set(units)) > 1:
        return None
    return Measure(min=lo, typ=typ, max=hi, unit=units[0])


def measures_equal(a: Measure, b: Measure, rel_tol: float = 1e-6) -> bool:
    if (a.unit or "") != (b.unit or ""):
        return False
    for x, y in ((a.min, b.min), (a.typ, b.typ), (a.max, b.max)):
        if x is None and y is None:
            continue
        if x is None or y is None:
            return False
        if abs(x - y) > rel_tol * max(1.0, abs(x), abs(y)):
            return False
    return True


_PREFIXED = {"V", "A", "W", "Hz", "bps", "ohm"}
_PREFIXES = ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ"))


def display_scale(m: Measure) -> tuple[float, str]:
    """Pick a readable SI prefix for display: 0.0022 A -> mA, 15000 V -> kV."""
    unit = m.unit or ""
    if unit not in _PREFIXED:
        return 1.0, {"degC": "°C"}.get(unit, unit)
    nonzero = [abs(x) for x in (m.min, m.typ, m.max) if x]
    smallest = min(nonzero) if nonzero else 0.0
    factor, prefix = 1.0, ""
    if smallest:
        for f, p in _PREFIXES:
            if smallest >= f:
                factor, prefix = f, p
                break
        else:
            factor, prefix = _PREFIXES[-1]
    base = "Ω" if unit == "ohm" else unit
    return factor, prefix + base


def format_measure(m: Measure) -> str:
    """Human-readable rendering: '9 – 36 V', 'max 2 W', '±15 kV', '1.1 (max 2.2) mA'."""
    if m.is_empty():
        return ""
    factor, unit = display_scale(m)

    def f(x: float) -> str:
        return f"{round(x / factor, 9):.12g}"

    sp = "" if unit in {"%", "°C"} else " "
    if m.min is not None and m.max is not None and m.min == -m.max and m.typ is None:
        return f"±{f(m.max)}{sp}{unit}".strip()
    parts = []
    if m.min is not None and m.max is not None:
        core = f"{f(m.min)} – {f(m.max)}"
        if m.typ is not None:
            core += f" (typ {f(m.typ)})"
        parts.append(core)
    elif m.typ is not None:
        parts.append(f(m.typ))
        if m.max is not None:
            parts.append(f"(max {f(m.max)})")
        if m.min is not None:
            parts.append(f"(min {f(m.min)})")
    elif m.max is not None:
        parts.append(f"max {f(m.max)}")
    elif m.min is not None:
        parts.append(f"min {f(m.min)}")
    return f"{' '.join(parts)}{sp}{unit}".strip()
