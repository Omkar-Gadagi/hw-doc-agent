"""Facts: the only values a generated document may contain.

Built from an approved HardwareProfile. Each fact has a key the LLM writes as a
placeholder ({{power.input_voltage}}) and a display string the renderer puts in.
Measures also expose their parts ({{power.input_voltage.max}}).
"""

import re
from dataclasses import dataclass

from app.profile.schema import BomLine, HardwareProfile, Measure, ProfileField
from app.profile.units import display_scale, format_measure

PARTS = ("min", "typ", "max")


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    category: str
    display: str
    value: Measure | None = None  # for measures: lets typed quantities be matched back
    conditions: str | None = None  # "at 24 V", "RS485 lines": printed with the value in prose
    bare: str | None = None  # the value without "max" / "min" wording, for "up to {{x}}"


def _natural(s: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s))


def connectors(profile: HardwareProfile) -> list[str]:
    return sorted({p.connector for p in profile.pins}, key=_natural)


def prose_measure(m: Measure) -> str:
    """A measure as it reads in a sentence: '9–36 V (typical 24 V)', '85 mA typical,
    160 mA maximum', '2 W maximum', '−40 °C to 85 °C'. Tables keep their own columns."""
    if m.is_empty():
        return ""
    factor, unit = display_scale(m)
    sp = "" if unit in {"%"} else " "

    def q(x: float) -> str:
        return f"{round(x / factor, 9):.12g}{sp}{unit}".strip()

    def n(x: float) -> str:
        return f"{round(x / factor, 9):.12g}"

    if m.min is not None and m.max is not None and m.min == -m.max and m.typ is None:
        return f"±{q(m.max)}"
    if m.min is not None and m.max is not None:
        core = f"{q(m.min)} to {q(m.max)}" if m.min < 0 else f"{n(m.min)}–{q(m.max)}"
        return core + (f" (typical {q(m.typ)})" if m.typ is not None else "")
    if m.typ is not None:
        extra = [f"{q(m.max)} maximum"] if m.max is not None else []
        extra += [f"{q(m.min)} minimum"] if m.min is not None else []
        return ", ".join([f"{q(m.typ)} typical" if extra else q(m.typ), *extra])
    if m.max is not None:
        return f"{q(m.max)} maximum"
    assert m.min is not None
    return f"{q(m.min)} minimum"


def bare_measure(m: Measure) -> str | None:
    """The single number of a max-only / min-only value ('2 W'), else None."""
    given = [x for x in (m.min, m.typ, m.max) if x is not None]
    if len(given) != 1:
        return None
    return format_measure(Measure(typ=given[0], unit=m.unit))


_KEY_UNITS = (
    ("_khz", "kHz"),
    ("_mhz", "MHz"),
    ("_hz", "Hz"),
    ("_ms", "ms"),
    ("_us", "µs"),
    ("interval_s", "s"),
    ("timeout_s", "s"),
    ("_sec", "s"),
    ("_kbps", "kbps"),
)

_BUSES = ("RS485", "RS422", "CAN", "PROFIBUS", "LIN")


def _ohms(value: str) -> str:
    """BOM resistor notation to prose: '120R' -> '120 Ω', '4K7' -> '4.7 kΩ'."""
    m = re.fullmatch(r"(\d+)([RKM])(\d*)", value.strip().upper())
    if not m:
        return value
    num = m.group(1) + (f".{m.group(3)}" if m.group(3) else "")
    return f"{num} {'' if m.group(2) == 'R' else m.group(2).replace('K', 'k')}Ω"


def bom_line(profile: HardwareProfile, ref: str) -> BomLine | None:
    """The fitted BOM line for one reference designator (J1, SW1)."""
    return next((b for b in profile.bom if not b.dnp and ref in b.refs), None)


def part_text(b: BomLine) -> str:
    """'2-pin 5.08' + Phoenix Contact 1715721 -> '2-pin 5.08 mm terminal block (Phoenix
    Contact 1715721)': what an installer needs to buy the mating part."""
    kind = re.sub(r"\b(\d\.\d{1,2})\b(?!\s*mm)", r"\1 mm", (b.value or "").strip())
    foot = (b.footprint or "").upper()
    if foot.startswith("TB") and "terminal" not in kind.lower():
        kind = f"{kind} terminal block".strip()
    maker = " ".join(x for x in (b.manufacturer, b.mpn) if x)
    return f"{kind} ({maker})" if kind and maker else kind or maker


def firmware_default(f: ProfileField) -> Measure | None:
    """A single value from firmware config for a field whose approved value is a range."""
    if not isinstance(f.value, Measure):
        return None
    if sum(x is not None for x in (f.value.min, f.value.typ, f.value.max)) < 2:
        return None  # a single value is itself the setting
    for o in f.observations:
        v = o.value
        if (
            o.source.file_kind == "firmware_config"
            and isinstance(v, Measure)
            and v.typ is not None
            and v.min is None
            and v.max is None
        ):
            return v
    return None


_PART_LABEL = re.compile(
    r"^(?P<name>[A-Z][A-Z0-9-]*)\s+(?:button|switch|key)\b(?:\s*\(.*\))?$", re.I
)
_PRESS = re.compile(r"^((?i:press and hold|hold|press|push))\b(?!\s+(?:the\s+)?[A-Z0-9]{2,}\b)")


def name_the_part(label: str, display: str) -> str:
    """A button's description written for its own table row ("Hold while applying power
    ...") says which button once it stands alone in a sentence: "Hold BOOT while ..."."""
    m = _PART_LABEL.match(label.strip())
    if not m:
        return display
    return _PRESS.sub(lambda v: f"{v.group(1)} {m.group('name')}", display, count=1)


def build_facts(profile: HardwareProfile) -> dict[str, Fact]:
    facts: dict[str, Fact] = {}
    for f in profile.fields.values():
        if f.value is None or not f.display:
            continue  # missing or "not applicable": nothing to say
        measure = f.value if isinstance(f.value, Measure) else None
        display = prose_measure(measure) if measure is not None else f.display
        # A config flag reads "On"/"Off" to people, never "True"/"False".
        display = {"true": "On", "false": "Off"}.get(display.strip().lower(), display)
        # A config number whose unit is only in its key ("probe_i2c_khz" = 100 -> "100 kHz").
        unit = next((u for sfx, u in _KEY_UNITS if f.key.lower().endswith(sfx)), None)
        if (
            unit
            and f.key.startswith("firmware.config.")
            and re.fullmatch(r"-?\d+(?:\.\d+)?", display)
        ):
            display = f"{display} {unit}"
        display = name_the_part(f.label, display)
        bare = bare_measure(measure) if measure is not None else None
        facts[f.key] = Fact(f.key, f.label, f.category, display, measure, f.conditions, bare)
        if isinstance(f.value, Measure):
            for part in PARTS:
                x = getattr(f.value, part)
                if x is not None:
                    m = Measure(typ=x, unit=f.value.unit)
                    facts[f"{f.key}.{part}"] = Fact(
                        f"{f.key}.{part}", f"{f.label} ({part})", f.category, format_measure(m), m
                    )

        # The firmware's configured value, kept apart from the rated range it falls in
        # ("supports 1.2-921.6 kbps" vs "default 115.2 kbps").
        default = firmware_default(f)
        if default is not None:
            facts[f"{f.key}.default"] = Fact(
                f"{f.key}.default",
                f"{f.label} (firmware default)",
                f.category,
                format_measure(default),
                default,
            )

    # What the BOM says about the board itself.
    termish = [b for b in profile.bom if not b.dnp and "terminat" in (b.description or "").lower()]
    # Resistors are the termination; a switch that mentions it only turns it on or off.
    term = [b for b in termish if all(re.match(r"R\d", r) for r in b.refs)]
    switches = [r for b in termish for r in b.refs if re.fullmatch(r"(?:SW|S|JP)\d+", r)]
    if term:
        refs = ", ".join(r for b in term for r in b.refs)
        values = ", ".join(
            dict.fromkeys(_ohms(b.value or b.mpn or "") for b in term if b.value or b.mpn)
        )
        buses = sorted(
            {bus for b in term for bus in _BUSES if bus in (b.description or "").upper()}
        )
        switched = sorted(
            {
                m.group(1)
                for b in term
                for m in [re.search(r"switched by\s+([A-Z]+\d+)", b.description or "", re.I)]
                if m
            }
            | set(switches)
        )
        facts["board.termination"] = Fact(
            "board.termination",
            "Termination resistors fitted on the board",
            "derived",
            f"{values} termination resistors fitted on the board ({refs}"
            + (f", for {'/'.join(buses)}" if buses else "")
            + ")"
            + (f", switched on or off with {', '.join(switched)}" if switched else ""),
        )
    # Switches and jumpers: what the BOM says they are for ("SW1: DIP switch RS485
    # termination and bias"), so a guide can say which switch to set.
    for b in profile.bom:
        if b.dnp or not b.description:
            continue
        for ref in b.refs:
            if re.fullmatch(r"(?:SW|S|JP)\d+", ref) and re.search(
                r"switch|jumper", b.description, re.I
            ):
                facts[f"board.switch.{ref}"] = Fact(
                    f"board.switch.{ref}", f"{ref} function", "derived", f"{ref} ({b.description})"
                )

    # Derived facts, so prose never has to count or list things itself.
    types = []
    for i in profile.interfaces:
        if i.type != "Power" and i.type not in types:
            types.append(i.type)
    if types:
        facts["interfaces.list"] = Fact(
            "interfaces.list", "Interfaces", "derived", ", ".join(types)
        )
    conns = connectors(profile)
    if conns:
        facts["connectors.list"] = Fact(
            "connectors.list", "Connectors", "derived", ", ".join(conns)
        )
        facts["connectors.count"] = Fact(
            "connectors.count", "Number of connectors", "derived", str(len(conns))
        )
    for c in conns:
        b = bom_line(profile, c)
        if b is not None and part_text(b):
            facts[f"connector.{c}.type"] = Fact(
                f"connector.{c}.type", f"{c} connector type", "derived", part_text(b)
            )
        pins = [p for p in profile.pins if p.connector == c]
        facts[f"connector.{c}.pin_count"] = Fact(
            f"connector.{c}.pin_count", f"{c} pin count", "derived", str(len(pins))
        )
        for p in pins:  # "J4 pin 1 supplies 3.3 V" can then be checked and linked
            if p.voltage is not None and not p.voltage.is_empty():
                k = f"connector.{c}.pin.{re.sub(r'[^A-Za-z0-9_]', '_', str(p.pin))}.voltage"
                facts[k] = Fact(
                    k,
                    f"{c} pin {p.pin} ({p.signal}) voltage",
                    "derived",
                    format_measure(p.voltage),
                    value=p.voltage,
                )
        kinds = [i.type for i in profile.interfaces if i.connector == c]
        if kinds:
            facts[f"connector.{c}.interfaces"] = Fact(
                f"connector.{c}.interfaces", f"{c} interfaces", "derived", ", ".join(kinds)
            )
    return facts


def select(facts: dict[str, Fact], prefixes: tuple[str, ...]) -> dict[str, Fact]:
    """Facts whose key starts with any prefix ('*' = all except raw firmware settings
    and component datasheet values)."""
    if "*" in prefixes:
        return {
            k: f
            for k, f in facts.items()
            if not k.startswith(("firmware.config.", "component.")) and not _is_part(k)
        }
    return {k: f for k, f in facts.items() if k.startswith(prefixes) and not _is_part(k)}


def _is_part(key: str) -> bool:
    return key.rsplit(".", 1)[-1] in PARTS
