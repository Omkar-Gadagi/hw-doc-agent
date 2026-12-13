"""Parse engineering values ("9–36 VDC", "-40 to +85 °C", "±15 kV", "max 2 W") into Measures
in canonical units, using pint for conversions."""

import re
from functools import lru_cache

import pint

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


# A number not glued to a preceding letter/digit ("RS485", "MAX3485" are not values).
_NUM = r"(?<![A-Za-z0-9_.])[-+±]?\s?\d+(?:[.,]\d+)?"
_UNIT = r"(?:°\s?[CF]|ºC|℃|%\s?RH|%|[a-zA-Zµμ΅Ω/]+(?:\s?(?:DC|AC|dc|ac))?)"
_SEP = r"(?:to|\.\.\.?|…|-|–|—|~)"

_RANGE_RE = re.compile(
    rf"(?P<a>{_NUM})\s*(?P<ua>{_UNIT})?\s*{_SEP}\s*(?P<b>{_NUM})\s*(?P<ub>{_UNIT})?", re.UNICODE
)
_SINGLE_RE = re.compile(rf"(?P<a>{_NUM})\s*(?P<ua>{_UNIT})?", re.UNICODE)
_MAX_WORDS = re.compile(r"(?:\bmax(?:imum)?\b|≤|<=|<|\bup to\b|\bupto\b)", re.I)
_MIN_WORDS = re.compile(r"(?:\bmin(?:imum)?\b|≥|>=|>|\bat least\b)", re.I)
_TYP_WORDS = re.compile(r"\btyp(?:ical)?\b|\bnom(?:inal)?\b", re.I)


def _num(s: str) -> float:
    return float(s.replace(" ", "").replace(",", ".").replace("+", ""))


def _plausible_unit(u: str | None) -> str | None:
    """Drop 'units' that are really words ('to', 'max', 'and')."""
    if u is None:
        return None
    if u.lower() in {"to", "max", "min", "typ", "and", "or", "x", "at", "per"}:
        return None
    return u


def parse_measure(
    text: str, *, dimension: str | None = None, default_unit: str | None = None
) -> Measure | None:
    """Parse free text into a Measure, or None if no number is present."""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    s = s.replace("−", "-")  # unicode minus

    m = _RANGE_RE.search(s)
    if m:
        ua = _plausible_unit(m.group("ua"))
        ub = _plausible_unit(m.group("ub"))
        unit = ub or ua or default_unit
        a = _num(m.group("a").replace("±", ""))
        b = _num(m.group("b").replace("±", ""))
        a, _ = to_canonical(a, ua or unit, dimension)
        b, unit_c = to_canonical(b, unit, dimension)
        lo, hi = (a, b) if a <= b else (b, a)
        return Measure(min=lo, max=hi, unit=unit_c)

    m = _SINGLE_RE.search(s)
    if not m:
        return None
    raw = m.group("a").replace(" ", "")
    unit = _plausible_unit(m.group("ua")) or default_unit
    value, unit_c = to_canonical(_num(raw.replace("±", "")), unit, dimension)
    if raw.startswith("±"):
        return Measure(min=-abs(value), max=abs(value), unit=unit_c)
    before = s[: m.start()]
    if _MAX_WORDS.search(before):
        return Measure(max=value, unit=unit_c)
    if _MIN_WORDS.search(before):
        return Measure(min=value, unit=unit_c)
    return Measure(typ=value, unit=unit_c)


def measure_from_columns(
    min_text: str | None,
    typ_text: str | None,
    max_text: str | None,
    unit: str | None,
    dimension: str | None,
) -> Measure | None:
    """Spec tables with separate Min / Typ / Max columns."""

    def one(t: str | None) -> float | None:
        if t is None or not str(t).strip() or str(t).strip() in {"-", "–", "—", "n/a", "N/A"}:
            return None
        m = parse_measure(str(t), dimension=dimension, default_unit=unit)
        if m is None:
            return None
        return m.typ if m.typ is not None else (m.max if m.max is not None else m.min)

    lo, typ, hi = one(min_text), one(typ_text), one(max_text)
    if lo is None and typ is None and hi is None:
        return None
    _, canonical = to_canonical(0.0, unit, dimension)
    return Measure(min=lo, typ=typ, max=hi, unit=canonical)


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
