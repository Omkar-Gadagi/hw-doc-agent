"""Deterministic Markdown tables rendered straight from the approved profile.

The LLM never writes a table, so pinouts, ratings and settings are exact by construction.
"""

from collections.abc import Callable

from app.docs.facts import connectors
from app.profile.schema import HardwareProfile, Measure, ProfileField
from app.profile.units import display_scale, format_measure

EMPTY = "_No data for this table in the approved profile._"


def _cell(s: object) -> str:
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def md_table(head: list[str], rows: list[list[object]]) -> str:
    if not rows:
        return EMPTY
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _num(x: float | None, factor: float) -> str:
    if x is None:
        return ""
    return f"{x / factor:.6g}"


def _fields(profile: HardwareProfile, categories: tuple[str, ...]) -> list[ProfileField]:
    found = [
        f
        for f in profile.fields.values()
        if f.category in categories and f.value is not None and f.display
    ]
    # Group by category in the order asked for, catalog-style keys inside each group.
    return sorted(found, key=lambda f: categories.index(f.category))


def _is_rating(f: ProfileField) -> bool:
    m = f.value
    return (
        f.category == "protection"
        and isinstance(m, Measure)
        and sum(x is not None for x in (m.min, m.typ, m.max)) == 1
    )


def ratings(profile: HardwareProfile, categories: tuple[str, ...]) -> str:
    """Measures as Parameter | Min | Typ | Max | Unit, then text values as Parameter | Value."""
    fields = _fields(profile, categories)
    rated = [f for f in fields if _is_rating(f)]
    measures = [f for f in fields if isinstance(f.value, Measure) and f not in rated]
    texts = [f for f in fields if not isinstance(f.value, Measure)]
    parts = []
    if measures:
        rows = []
        with_cond = any(f.conditions for f in measures)
        for f in measures:
            m = f.value
            assert isinstance(m, Measure)
            if m.unit in ("%", "%RH") or m.unit is None:
                factor, unit = 1.0, m.unit or ""
            else:
                factor, unit = display_scale(m)
            row = [f.label, _num(m.min, factor), _num(m.typ, factor), _num(m.max, factor), unit]
            rows.append([*row, f.conditions or ""] if with_cond else row)
        head = ["Parameter", "Min", "Typ", "Max", "Unit"]
        parts.append(md_table([*head, "Conditions"] if with_cond else head, rows))
    if rated:
        # ESD and isolation are withstand levels: one rated value, not a maximum.
        rows = []
        for f in rated:
            m = f.value
            assert isinstance(m, Measure)
            v = next(x for x in (m.max, m.typ, m.min) if x is not None)
            factor, unit = display_scale(Measure(typ=v, unit=m.unit))
            rows.append([f.label, f"{_num(v, factor)} {unit}".strip(), f.conditions or ""])
        parts.append(md_table(["Parameter", "Rating", "Conditions"], rows))
    if texts:
        parts.append(
            md_table(
                ["Parameter", "Value"],
                [
                    [f.label, f.display + (f" ({f.conditions})" if f.conditions else "")]
                    for f in texts
                ],
            )
        )
    return "\n\n".join(parts) if parts else EMPTY


def key_values(profile: HardwareProfile, categories: tuple[str, ...]) -> str:
    return md_table(
        ["Parameter", "Value"], [[f.label, f.display] for f in _fields(profile, categories)]
    )


_RATE_KEYS = {
    "RS485": ("interface.rs485.baud_rate",),
    "CAN": ("interface.can.bitrate",),
    "UART": ("interface.uart.baud_rate",),
    "USB": ("interface.usb",),
    "Ethernet": ("interface.ethernet",),
}


def interfaces(profile: HardwareProfile) -> str:
    rows = []
    for i in profile.interfaces:
        if i.type == "Power":
            continue
        details = []
        for key in _RATE_KEYS.get(i.type, ()):
            f = profile.fields.get(key)
            if f is not None and f.value is not None:
                details.append(
                    format_measure(f.value) if isinstance(f.value, Measure) else f.display
                )
        rows.append(
            [i.type, i.connector or "", ", ".join(i.signals), "; ".join(d for d in details if d)]
        )
    return md_table(["Interface", "Connector", "Signals", "Details"], rows)


def _pin_rows(profile: HardwareProfile, connector: str | None) -> list[list[object]]:
    rows = []
    for p in profile.pins:
        if connector is not None and p.connector != connector:
            continue
        desc = "; ".join(
            x for x in (p.function, p.notes, format_measure(p.voltage) if p.voltage else None) if x
        )
        row = [p.pin, p.signal, p.direction if p.direction != "unknown" else "", desc]
        rows.append(row if connector is not None else [p.connector, *row])
    return rows


def pins(profile: HardwareProfile) -> str:
    return md_table(
        ["Connector", "Pin", "Signal", "Direction", "Description"], _pin_rows(profile, None)
    )


def pins_by_connector(profile: HardwareProfile) -> str:
    conns = connectors(profile)
    if not conns:
        return EMPTY
    parts = []
    for c in conns:
        kinds = ", ".join(i.type for i in profile.interfaces if i.connector == c)
        parts.append(f"#### {c}" + (f" ({kinds})" if kinds else ""))
        parts.append(md_table(["Pin", "Signal", "Direction", "Description"], _pin_rows(profile, c)))
    return "\n\n".join(parts)


def connector_summary(profile: HardwareProfile) -> str:
    from app.docs.facts import bom_line, part_text

    rows = []
    for c in connectors(profile):
        n = sum(1 for p in profile.pins if p.connector == c)
        kinds = ", ".join(i.type for i in profile.interfaces if i.connector == c)
        b = bom_line(profile, c)
        rows.append([c, n, kinds, part_text(b) if b else ""])
    if not any(r[3] for r in rows):
        return md_table(["Connector", "Pins", "Used for"], [r[:3] for r in rows])
    # "Pins" counts the pins in use: an RJ45 has 8 positions, 10/100 uses 4.
    return md_table(["Connector", "Pins used", "Used for", "Type (part)"], rows)


_ACRONYMS = {"rs485", "rs232", "can", "usb", "uart", "led", "i2c", "spi", "fw", "hw", "id", "ip"}
_SUFFIX_UNITS = {"ms": "ms", "s": "s", "us": "µs", "hz": "Hz", "khz": "kHz", "bps": "bps", "v": "V"}


def setting_label(key: str) -> str:
    """'rs485_modbus_address' -> 'RS485 Modbus address'; 'watchdog_ms' -> 'Watchdog (ms)'."""
    words = key.replace(".", "_").split("_")
    unit = None
    if len(words) > 1 and words[-1].lower() in _SUFFIX_UNITS:
        unit = _SUFFIX_UNITS[words.pop().lower()]
    out = [w.upper() if w.lower() in _ACRONYMS else w.lower() for w in words if w]
    out = [{"MODBUS": "Modbus", "modbus": "Modbus", "baud": "baud rate"}.get(w, w) for w in out]
    if out and out[0][0].islower():
        out[0] = out[0].capitalize()
    return " ".join(out) + (f" ({unit})" if unit else "")


def settings(profile: HardwareProfile) -> str:
    """What the unit does out of the box: firmware defaults, next to the supported range.
    A rated range is never shown as a default."""
    from app.docs.facts import firmware_default

    rows: list[list[object]] = []
    used: set[tuple[str, str]] = set()  # (file, locator) of config readings already shown
    fw = profile.fields.get("firmware.version")
    if fw is not None and fw.value is not None and fw.display:
        rows.append(["Firmware version", fw.display, ""])
        used |= {(o.source.file_name, o.source.locator) for o in fw.observations}
    for f in profile.fields.values():
        if f.category != "interface" or not isinstance(f.value, Measure):
            continue
        default = firmware_default(f)
        rng = format_measure(f.value)
        if default is not None:
            rows.append([f.label, format_measure(default), rng])
            used |= {
                (o.source.file_name, o.source.locator)
                for o in f.observations
                if o.source.file_kind == "firmware_config"
            }
        elif any(o.source.file_kind == "firmware_config" for o in f.observations):
            rows.append([f.label, rng, ""])  # the configured value itself
            used |= {(o.source.file_name, o.source.locator) for o in f.observations}
    for f in profile.fields.values():  # a spec's own table of configurable parameters
        if f.category == "setting" and f.value is not None and f.display:
            rows.append([f.label, f.display, f.conditions or ""])
    shown_rev = "product.revision" in profile.fields
    for f in profile.fields.values():
        if f.category != "firmware_config" or f.value is None or not f.display:
            continue
        if all((o.source.file_name, o.source.locator) in used for o in f.observations):
            continue  # already shown above under its readable name
        name = f.key.removeprefix("firmware.config.")
        if "version" in name and fw is not None:
            continue
        if "revision" in name and shown_rev:
            continue
        if any(o.source.raw_text == r[1] for r in rows for o in f.observations):
            continue
        shown = {"true": "On", "false": "Off"}.get(f.display.strip().lower(), f.display)
        rows.append([setting_label(name), shown, ""])  # "Network dhcp: On", not "True"
    seen: set[tuple[str, str]] = set()
    unique = []
    for r in rows:  # the same setting read from two config files
        sig = (str(r[0]).lower(), str(r[1]))
        if sig not in seen:
            seen.add(sig)
            unique.append(r)
    if not any(r[2] for r in unique):
        return md_table(["Setting", "Default"], [r[:2] for r in unique])
    return md_table(["Setting", "Default", "Supported"], unique)


_SHOWN_ELSEWHERE = {
    "product",
    "power",
    "protection",
    "interface",
    "processor",
    "memory",
    "firmware",
    "compliance",
    "environmental",
    "mechanical",
    "reliability",
    "firmware_config",
    "setting",
    "component",
}


def other_specs(profile: HardwareProfile) -> str:
    """Every approved value no other Datasheet table shows (indicators, uncatalogued
    rows from the spec sheet), so nothing approved silently drops out of the document."""
    cats = tuple(
        dict.fromkeys(
            f.category for f in profile.fields.values() if f.category not in _SHOWN_ELSEWHERE
        )
    )
    if not cats:
        return EMPTY
    return ratings(profile, cats)


def wiring_list(profile: HardwareProfile) -> str:
    """The files' own wiring table (wire, from, to, colour, size), printed as written."""
    parts = [md_table(t.columns, t.rows) for t in profile.tables if t.kind == "wiring"]
    return "\n\n".join(parts) if parts else EMPTY


TABLES: dict[str, Callable[[HardwareProfile], str]] = {
    "ratings_electrical": lambda p: ratings(p, ("power", "protection")),
    "ratings_environmental": lambda p: ratings(p, ("environmental", "mechanical", "reliability")),
    "other": other_specs,
    "processing": lambda p: key_values(p, ("processor", "memory", "firmware")),
    "ordering": lambda p: key_values(p, ("product", "compliance")),
    "interfaces": interfaces,
    "pins": pins,
    "pins_by_connector": pins_by_connector,
    "connectors": connector_summary,
    "settings": settings,
    "wiring_list": wiring_list,
}
