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


def ratings(profile: HardwareProfile, categories: tuple[str, ...]) -> str:
    """Measures as Parameter | Min | Typ | Max | Unit, then text values as Parameter | Value."""
    fields = _fields(profile, categories)
    measures = [f for f in fields if isinstance(f.value, Measure)]
    texts = [f for f in fields if not isinstance(f.value, Measure)]
    parts = []
    if measures:
        rows = []
        for f in measures:
            m = f.value
            assert isinstance(m, Measure)
            if m.unit == "%" or m.unit is None:
                factor, unit = 1.0, m.unit or ""
            else:
                factor, unit = display_scale(m)
            rows.append(
                [f.label, _num(m.min, factor), _num(m.typ, factor), _num(m.max, factor), unit]
            )
        parts.append(md_table(["Parameter", "Min", "Typ", "Max", "Unit"], rows))
    if texts:
        parts.append(md_table(["Parameter", "Value"], [[f.label, f.display] for f in texts]))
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
    rows = []
    for c in connectors(profile):
        n = sum(1 for p in profile.pins if p.connector == c)
        kinds = ", ".join(i.type for i in profile.interfaces if i.connector == c)
        rows.append([c, n, kinds])
    return md_table(["Connector", "Pins", "Used for"], rows)


def settings(profile: HardwareProfile) -> str:
    rows = []
    for f in profile.fields.values():
        if f.value is None or not f.display:
            continue
        if f.key == "firmware.version" or f.category == "interface":
            rows.append([f.label, f.display])
    for f in profile.fields.values():
        if f.category == "firmware_config" and f.value is not None and f.display:
            rows.append([f"`{f.key.removeprefix('firmware.config.')}`", f.display])
    return md_table(["Setting", "Default"], rows)


TABLES: dict[str, Callable[[HardwareProfile], str]] = {
    "ratings_electrical": lambda p: ratings(p, ("power", "protection")),
    "ratings_environmental": lambda p: ratings(p, ("environmental", "mechanical")),
    "processing": lambda p: key_values(p, ("processor", "memory", "firmware")),
    "ordering": lambda p: key_values(p, ("product", "compliance")),
    "interfaces": interfaces,
    "pins": pins,
    "pins_by_connector": pins_by_connector,
    "connectors": connector_summary,
    "settings": settings,
}
