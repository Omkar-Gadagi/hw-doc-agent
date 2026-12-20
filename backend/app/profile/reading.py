"""Read one written value ("18 V to 60 V DC (nominal 48 V)") into a Measure.

Every company writes values its own way, so the rule here is: understand the whole text
or say so. `read_value` returns a Measure only when each number of the right kind has a
clear role (min / typical / max); whatever else the text says ("at 24 V", "AC",
"non-condensing") comes back as a note that is kept with the value. When the text is
ambiguous ("5 A continuous, 10 A peak") the caller keeps the original words, which are
always right, instead of a number that may be wrong.
"""

import re
from dataclasses import dataclass

from app.profile.schema import Measure

MAX_NOTE = 120


@dataclass(frozen=True)
class Reading:
    measure: Measure | None
    note: str | None = None  # what the text says besides the numbers used


@dataclass
class _Qty:
    start: int
    end: int
    value: float
    pm: bool  # written with ±
    unit: str | None
    word: str | None  # a word right after the number that is not a unit of this kind
    role: str | None = None


_SPACES = re.compile(r"[\u00a0\u2000-\u200b\u202f\u205f\u3000]")
_THOUSANDS = re.compile(
    r"(?<![\d.,])(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d?(?:,\d{2})+,\d{3})(?![\d,])"
)
# A standard's number is never a value: "IEC 60068-2-1", "EN55032", "MIL-STD-810G".
_STANDARD = re.compile(
    r"\b(?:IEC|EN|ISO|UL|CSA|VDE|IS|ASTM|IPC|CISPR|JEDEC|JESD|ANSI|IEEE|DIN|ETSI|AIS|SAE|NEMA|"
    r"MIL[- ]?STD|FCC\s+Part|Part)(?:[/ ](?:IEC|EN|ISO))?[- ]?[A-Z]?\d[\w.:/-]*",
    re.I,
)
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?P<sign>[-+±]?)\s?(?P<num>\d+(?:[.,]\d+)?)(?![\d])")
_UNIT = re.compile(
    r"\s?(?P<unit>°\s?[CF]\b|%\s?RH\b|%|[A-Za-zµμΩ²³·]+(?:/[A-Za-zµμΩ²³]+)?)"
    r"(?:\s?(?P<kind>DC|AC|RMS)\b)?",
    re.I,
)
_NOT_UNITS = {
    "to", "max", "maximum", "min", "minimum", "typ", "typical", "nom", "nominal", "rated",
    "and", "or", "x", "at", "per", "for", "in", "with", "through", "dc", "ac", "the", "is",
}  # fmt: skip
_SEP = re.compile(r"^\s*(?:to|through|thru|\.\.+|…|-|–|—|~|÷)\s*$", re.I)
_JOIN = re.compile(r"^\s*(?:/|to|\.\.+|…|-|–|—|~)?\s*$", re.I)
_QUAL = {
    "max": r"max(?:imum)?\b\.?|up\s?to\b|upto\b|≤|<=|<|less than\b|not exceeding\b|below\b",
    "min": r"min(?:imum)?\b\.?|≥|>=|>|at least\b|more than\b|above\b",
    "typ": r"typ(?:ical(?:ly)?)?\b\.?|nom(?:inal)?\b\.?|rated\b",
}
_ANY_QUAL = "|".join(_QUAL.values())
_BEFORE = {
    k: re.compile(rf"(?:^|[^A-Za-z])(?:{v})\s*[:=]?\s*\(?\s*$", re.I) for k, v in _QUAL.items()
}
_AFTER = {k: re.compile(rf"^\s*[(\[]?\s*(?:{v})\s*[)\]]?", re.I) for k, v in _QUAL.items()}
_QUALS = re.compile(rf"[(\[]?\s*(?<![A-Za-z])(?:{_ANY_QUAL})\s*[)\]]?", re.I)


def _current_kind(s: str) -> str:
    """'V a.c.', 'V~', 'Volts AC' -> 'V AC'. Mains must never read as plain volts."""
    s = re.sub(r"\b([ad])\.\s?c\b\.?", lambda m: m.group(1).upper() + "C", s, flags=re.I)
    s = re.sub(r"(?<=[VA])\s?[~∼](?!\s*[-+]?\d)", " AC", s)
    return re.sub(r"\bVolts?\s+(?=[AD]C\b)", "V ", s, flags=re.I)


def normalize(text: str, dimension: str | None = None) -> str:
    """The same text with look-alike characters and spelled-out signs made uniform."""
    s = _SPACES.sub(" ", text).strip()
    s = re.sub(r"[−‒‐‑]", "-", s)
    s = _current_kind(s.replace("ﬁ", "fi").replace("ﬂ", "fl"))  # PDF ligatures
    s = re.sub(r"[˚º⁰]", "°", s).replace("℃", "°C").replace("℉", "°F")
    s = re.sub(r"\+\s?/\s?[-–]", "±", s)
    s = re.sub(r"\bminus\s+(?=\d)", "-", s, flags=re.I)
    s = re.sub(r"\bplus\s+(?=\d)", "+", s, flags=re.I)
    s = re.sub(r"(?:°|\bdeg(?:rees?|s)?\b\.?)\s*(?:C(?:elsius|entigrade)?)\b", "°C", s, flags=re.I)
    s = re.sub(r"(?<=\d)(\s?)deg(?:rees?)?\s?\.?\s?C\b", r"\1°C", s, flags=re.I)
    if dimension == "temperature":
        s = re.sub(r"(?<=\d)\s?C\b", "°C", s)
    return _THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), s)


_UNIT_WORDS = {
    "volt": "V", "volts": "V", "amp": "A", "amps": "A", "ampere": "A", "amperes": "A",
    "milliamps": "mA", "mamps": "mA", "watt": "W", "watts": "W", "gm": "g", "gms": "g",
    "gram": "g", "grams": "g", "kgs": "kg", "kilograms": "kg", "kilogram": "kg",
    "hertz": "Hz", "inches": "inch", "mtr": "m", "mtrs": "m", "meters": "m", "metres": "m",
    "kb/s": "kbps", "mb/s": "Mbps", "kbits/s": "kbps", "mbits/s": "Mbps", "kbps": "kbps",
    "mbps": "Mbps", "mbit/s": "Mbps", "kbit/s": "kbps", "bits/s": "bps", "kbaud": "kbps",
    "rh": "%RH",
}  # fmt: skip
_VOLTS = re.compile(r"^(?P<u>[kmµuM]?V|[kmµuM]?A)(?P<k>dc|ac|rms|acrms|pp|p-p|pk)$", re.I)
_OHM = re.compile(r"^(?P<p>[kKmM]?)(?:ohms?|Ω)$", re.I)


def plain_unit(unit: str) -> tuple[str, str | None]:
    """('kVrms') -> ('kV', 'RMS'); ('Kgs') -> ('kg', None). DC is what everyone assumes
    for electronics, AC and RMS change the meaning and are handed back to be kept."""
    u = re.sub(r"[˚º⁰]\s?", "°", _current_kind(unit).strip().rstrip(".")).replace("℃", "°C")
    m = _VOLTS.match(re.sub(r"[\s()]+", "", u))
    if m:
        kind = {"dc": None, "acrms": "AC RMS", "p-p": "peak-to-peak", "pp": "peak-to-peak"}.get(
            m.group("k").lower(), m.group("k").upper()
        )
        base = m.group("u")
        return base[:-1] + base[-1].upper(), kind
    if u.lower() in _UNIT_WORDS:
        return _UNIT_WORDS[u.lower()], None
    m = _OHM.match(u)
    if m:
        return {"K": "k"}.get(m.group("p"), m.group("p")) + "ohm", None
    if u in {"KG", "Kg"}:
        return "kg", None
    if u in {"v", "Kv", "KV", "kv"}:
        return ("kV" if len(u) == 2 else "V"), None
    return u, None


def _quantities(s: str, dimension: str | None, kinds: list[str]) -> list[_Qty]:
    from app.profile.units import in_dimension

    out = []
    for m in _NUMBER.finditer(s):
        value = float(m.group("num").replace(",", "."))
        sign = m.group("sign")
        if sign == "-":
            # "8 -36 V", "4.5-60V": after another number the dash is a separator.
            prev = s[: m.start()].rstrip()
            if out and out[-1].end == len(prev):
                sign = ""
        u = _UNIT.match(s, m.end())
        unit, word, end = None, None, m.end()
        if u:
            raw = u.group("unit")
            if raw.lower() not in _NOT_UNITS:
                clean, kind = plain_unit(raw)
                if dimension == "data_rate" and clean in {"k", "K", "M"}:
                    clean = {"k": "kbps", "K": "kbps", "M": "Mbps"}[clean]
                if dimension is None or in_dimension(clean, dimension):
                    unit, end = clean, u.end()
                    kind = kind or ((u.group("kind") or "").upper() or None)
                    if kind and kind != "DC" and kind not in kinds:
                        kinds.append(kind)
                else:
                    word = raw
        out.append(_Qty(m.start(), end, -value if sign == "-" else value, sign == "±", unit, word))
    return out


def _role(s: str, q: _Qty, lo: int, hi: int) -> tuple[str | None, str | None]:
    before, after = s[lo : q.start], s[q.end : hi]
    b = next((k for k, r in _BEFORE.items() if r.search(before)), None)
    a = next((k for k, r in _AFTER.items() if r.search(after)), None)
    return b, a


def _note(s: str, used: list[_Qty], kinds: list[str]) -> str | None:
    rest = list(s)
    for q in used:
        for i in range(q.start, q.end):
            rest[i] = "\x00"
    text = re.sub(
        r"\x00+(?:\s*(?:to|through|thru|\.\.+|…|-|–|—|~|÷)\s*\x00+)?", " \x00 ", "".join(rest)
    )
    text = _QUALS.sub(" ", text)
    text = re.sub(r"\x00\s*(?:to|through|thru|and|\.\.+|…|-|–|—|~|÷)\s*\x00", " ", text)
    text = text.replace("\x00", " ")
    text = re.sub(
        r"\b(?:DC|between|from|approx(?:imately)?\.?|about|range|of)\b", " ", text, flags=re.I
    )
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:/.-–")
    if text.startswith("(") and text.endswith(")") and text.count("(") == 1:
        text = text[1:-1].strip()
    if text.count("(") != text.count(")"):
        text = text.replace("(", "").replace(")", "").strip()
    text = re.sub(r"^(?:@|at)\s*(?=\S)", "at ", text, flags=re.I)
    if not re.search(r"[A-Za-z]{2}|\d", text):
        text = ""
    # "230 V AC": the AC was read as part of the unit, so say it here.
    return ", ".join([*kinds, *([text] if text else [])]) or None


def read_value(
    text: str | None, *, dimension: str | None = None, default_unit: str | None = None
) -> Reading:
    """A Measure plus note, or Reading(None) when the text has no value of this kind or
    its numbers can't all be given a role."""
    from app.profile.units import to_canonical

    if text is None or not str(text).strip():
        return Reading(None)
    s = normalize(str(text), dimension)
    tolerance = re.fullmatch(
        r"\s*([-+]?\d+(?:\.\d+)?)\s*([A-Za-z°µΩ]+)\s*±\s*(\d+(?:\.\d+)?)\s*%\s*", s
    )
    if tolerance:
        nominal, raw_unit, percent = tolerance.groups()
        base, kind = plain_unit(raw_unit)
        if dimension is not None:
            from app.profile.units import in_dimension

            if not in_dimension(base, dimension):
                return Reading(None)
        n, unit = to_canonical(float(nominal), base, dimension)
        spread = abs(n) * float(percent) / 100
        return Reading(
            Measure(min=n - spread, typ=n, max=n + spread, unit=unit),
            ", ".join(x for x in (kind, f"±{percent}%") if x),
        )
    masked = _STANDARD.sub(lambda m: " " * len(m.group(0)), s)
    kinds: list[str] = []
    qs = _quantities(masked, dimension, kinds)

    # A number followed by some other word or unit ("at 24 V" in a current, "1 minute")
    # is not a value of this kind. A bare number takes the unit of its neighbour.
    for a, b in zip(reversed(qs[:-1]), reversed(qs[1:]), strict=True):
        if not a.unit and not a.word and b.word and _JOIN.match(masked[a.end : b.start]):
            a.word = b.word  # "50/60 Hz": the 50 is Hz as well
    good = [q for q in qs if q.unit or not q.word]
    with_unit = [q for q in good if q.unit]
    if default_unit:
        clean, kind = plain_unit(default_unit)
        default_unit = clean
        if kind and not with_unit:
            kinds.append(kind)
    for i, q in enumerate(good):
        if q.unit is None:
            later = next((x.unit for x in good[i + 1 :] if x.unit), None)
            sooner = next((x.unit for x in reversed(good[:i]) if x.unit), None)
            q.unit = later or sooner or default_unit
    if not good:
        return Reading(None)
    if dimension is None and len({q.unit for q in good}) > 1:
        return Reading(None)  # "24 V, 2 A" in a spec we don't know: keep the words

    conv: list[tuple[_Qty, float]] = []
    unit_out: str | None = None
    for q in good:
        v, unit_out = to_canonical(q.value, q.unit, dimension)
        conv.append((q, v))

    slots: dict[str, float] = {}

    def put(role: str, v: float) -> bool:
        if role in slots and abs(slots[role] - v) > 1e-9:
            return False
        slots[role] = v
        return True

    # One range "a to b", with "(min)" / "(max)" allowed next to the numbers.
    i = 0
    loose: list[int] = []
    ranges = 0
    while i < len(conv):
        if i + 1 < len(conv):
            a, b = conv[i][0], conv[i + 1][0]
            gap = _QUALS.sub(" ", masked[a.end : b.start])
            dash = not gap.strip() and masked[b.start : b.start + 1] == "-" and b.value >= 0
            between = gap.strip().lower() == "and" and re.search(
                r"\bbetween\s*$", masked[: a.start], re.I
            )
            if not a.pm and not b.pm and (_SEP.match(gap) or dash or between):
                lo, hi = sorted((conv[i][1], conv[i + 1][1]))
                ranges += 1
                if ranges > 1 or not (put("min", lo) and put("max", hi)):
                    return Reading(None)
                i += 2
                continue
        loose.append(i)
        i += 1

    before_style = False
    roleless: list[int] = []
    for n, i in enumerate(loose):
        q, v = conv[i]
        lo = conv[i - 1][0].end if i else 0
        hi = conv[i + 1][0].start if i + 1 < len(conv) else len(masked)
        b, a = _role(masked, q, lo, hi)
        if n == 0 and b:
            before_style = True
        role = (b or a) if before_style else (a or b)
        if q.pm:
            if role or ranges:
                return Reading(None)
            roleless.append(i)
        elif role:
            if not put(role, v):
                return Reading(None)
        else:
            roleless.append(i)

    plain = [i for i in roleless if not conv[i][0].pm]
    pms = [i for i in roleless if conv[i][0].pm]
    values = {round(conv[i][1], 9) for i in plain}
    if len(values) > 1 or len(pms) > 1:
        return Reading(None)
    if plain:
        if ranges or "typ" in slots:
            return Reading(None)  # "18-60 V, 48 V": the role of the extra number is unsaid
        slots["typ"] = conv[plain[0]][1]
    if pms:
        d = abs(conv[pms[0]][1])
        centre = slots.get("typ", 0.0)
        if "min" in slots or "max" in slots:
            return Reading(None)
        slots["min"], slots["max"] = centre - d, centre + d

    lo_v, hi_v = slots.get("min"), slots.get("max")
    if lo_v is not None and hi_v is not None and lo_v > hi_v:
        return Reading(None)
    note = _note(s, [q for q, _ in conv], kinds)
    if note and len(note) > MAX_NOTE:
        return Reading(None)  # a paragraph, not a value
    return Reading(Measure(min=lo_v, typ=slots.get("typ"), max=hi_v, unit=unit_out), note)


def mentions(text: str, dimension: str) -> bool:
    """Does the text hold at least one number with a unit of this kind?"""
    masked = _STANDARD.sub(" ", normalize(text, dimension))
    return any(q.unit for q in _quantities(masked, dimension, []))
