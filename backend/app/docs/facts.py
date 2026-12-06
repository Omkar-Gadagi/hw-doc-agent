"""Facts: the only values a generated document may contain.

Built from an approved HardwareProfile. Each fact has a key the LLM writes as a
placeholder ({{power.input_voltage}}) and a display string the renderer puts in.
Measures also expose their parts ({{power.input_voltage.max}}).
"""

import re
from dataclasses import dataclass

from app.profile.schema import HardwareProfile, Measure
from app.profile.units import format_measure

PARTS = ("min", "typ", "max")


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    category: str
    display: str
    value: Measure | None = None  # for measures: lets typed quantities be matched back


def _natural(s: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s))


def connectors(profile: HardwareProfile) -> list[str]:
    return sorted({p.connector for p in profile.pins}, key=_natural)


def build_facts(profile: HardwareProfile) -> dict[str, Fact]:
    facts: dict[str, Fact] = {}
    for f in profile.fields.values():
        if f.value is None or not f.display:
            continue  # missing or "not applicable": nothing to say
        display = format_measure(f.value) if isinstance(f.value, Measure) else f.display
        measure = f.value if isinstance(f.value, Measure) else None
        facts[f.key] = Fact(f.key, f.label, f.category, display, measure)
        if isinstance(f.value, Measure):
            for part in PARTS:
                x = getattr(f.value, part)
                if x is not None:
                    m = Measure(typ=x, unit=f.value.unit)
                    facts[f"{f.key}.{part}"] = Fact(
                        f"{f.key}.{part}", f"{f.label} ({part})", f.category, format_measure(m), m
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
        pins = [p for p in profile.pins if p.connector == c]
        facts[f"connector.{c}.pin_count"] = Fact(
            f"connector.{c}.pin_count", f"{c} pin count", "derived", str(len(pins))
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
