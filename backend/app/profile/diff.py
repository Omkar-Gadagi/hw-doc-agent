"""Deterministic diff between two HardwareProfiles (no LLM).

Used by the version compare view and the Change Log. Fields are compared by value
(numbers in canonical units), pins by connector+pin, BOM by reference designator,
interfaces by type+connector.
"""

import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from app.profile.schema import BomLine, HardwareProfile, Measure, Pin, ProfileField
from app.profile.units import format_measure, measures_equal

ChangeKind = Literal["added", "removed", "changed"]


class FieldChange(BaseModel):
    key: str
    label: str
    category: str
    kind: ChangeKind
    before: str | None = None
    after: str | None = None


class PinChange(BaseModel):
    connector: str
    pin: str
    kind: ChangeKind
    before: str | None = None
    after: str | None = None


class BomChange(BaseModel):
    refs: list[str]
    kind: ChangeKind
    before: str | None = None
    after: str | None = None


class InterfaceChange(BaseModel):
    type: str
    connector: str | None
    kind: ChangeKind
    before: str | None = None
    after: str | None = None


class ProfileDiff(BaseModel):
    fields: list[FieldChange] = Field(default_factory=list)
    pins: list[PinChange] = Field(default_factory=list)
    bom: list[BomChange] = Field(default_factory=list)
    interfaces: list[InterfaceChange] = Field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.fields or self.pins or self.bom or self.interfaces)

    def count(self) -> int:
        return len(self.fields) + len(self.pins) + len(self.bom) + len(self.interfaces)


# ------------------------------------------------------------------ fields


def _same_value(a: ProfileField, b: ProfileField) -> bool:
    if isinstance(a.value, Measure) and isinstance(b.value, Measure):
        return measures_equal(a.value, b.value)
    if isinstance(a.value, Measure) or isinstance(b.value, Measure):
        return False
    if a.value is None or b.value is None:
        return a.value is None and b.value is None and a.display == b.display
    return str(a.value).strip().casefold() == str(b.value).strip().casefold()


def _show(f: ProfileField) -> str | None:
    if isinstance(f.value, Measure):
        return format_measure(f.value)
    return f.display if f.display is not None else (None if f.value is None else str(f.value))


def _has_value(f: ProfileField | None) -> bool:
    return f is not None and (f.value is not None or f.display is not None)


def _diff_fields(old: HardwareProfile, new: HardwareProfile) -> list[FieldChange]:
    out = []
    for key in sorted(set(old.fields) | set(new.fields)):
        a, b = old.fields.get(key), new.fields.get(key)
        ref = b or a
        assert ref is not None
        base = {"key": key, "label": ref.label, "category": ref.category}
        if a is None or not _has_value(a):
            if b is not None and _has_value(b):
                out.append(FieldChange(**base, kind="added", after=_show(b)))
            continue
        if b is None or not _has_value(b):
            out.append(FieldChange(**base, kind="removed", before=_show(a)))
            continue
        if not _same_value(a, b):
            out.append(FieldChange(**base, kind="changed", before=_show(a), after=_show(b)))
    return out


# ------------------------------------------------------------------ pins


def _pin_text(p: Pin) -> str:
    parts = [p.signal]
    if p.direction and p.direction != "unknown":
        parts.append(f"({p.direction})")
    if p.voltage is not None:
        parts.append(format_measure(p.voltage))
    if p.function:
        parts.append(f"· {p.function}")
    return " ".join(parts)


def _pin_key(p: Pin) -> tuple[str, str]:
    return (p.connector.upper(), p.pin.upper())


def _natural(s: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s))


def _diff_pins(old: HardwareProfile, new: HardwareProfile) -> list[PinChange]:
    a = {_pin_key(p): p for p in old.pins}
    b = {_pin_key(p): p for p in new.pins}
    out = []
    for k in sorted(set(a) | set(b), key=lambda k: (_natural(k[0]), _natural(k[1]))):
        pa, pb = a.get(k), b.get(k)
        ref = pb or pa
        assert ref is not None
        if pa is None:
            out.append(
                PinChange(connector=ref.connector, pin=ref.pin, kind="added", after=_pin_text(ref))
            )
        elif pb is None:
            out.append(
                PinChange(
                    connector=ref.connector, pin=ref.pin, kind="removed", before=_pin_text(ref)
                )
            )
        elif _pin_text(pa) != _pin_text(pb):
            out.append(
                PinChange(
                    connector=ref.connector,
                    pin=ref.pin,
                    kind="changed",
                    before=_pin_text(pa),
                    after=_pin_text(pb),
                )
            )
    return out


# ------------------------------------------------------------------ BOM


def _bom_text(b: BomLine) -> str:
    parts = [x for x in (b.value, b.mpn, b.manufacturer) if x]
    if b.footprint:
        parts.append(f"[{b.footprint}]")
    text = " · ".join(parts) if parts else (b.description or "part")
    return f"{text} (DNP)" if b.dnp else text


def _diff_bom(old: HardwareProfile, new: HardwareProfile) -> list[BomChange]:
    a = {r.upper(): (r, _bom_text(b)) for b in old.bom for r in b.refs}
    b = {r.upper(): (r, _bom_text(x)) for x in new.bom for r in x.refs}
    # Group refs that changed the same way: "R1, R2: 10k → 4.7k"
    groups: dict[tuple[str, str | None, str | None], list[str]] = defaultdict(list)
    for k in set(a) | set(b):
        ra, rb = a.get(k), b.get(k)
        if ra is None and rb is not None:
            groups[("added", None, rb[1])].append(rb[0])
        elif rb is None and ra is not None:
            groups[("removed", ra[1], None)].append(ra[0])
        elif ra is not None and rb is not None and ra[1] != rb[1]:
            groups[("changed", ra[1], rb[1])].append(rb[0])
    out = [
        BomChange(refs=sorted(refs, key=_natural), kind=kind, before=before, after=after)
        for (kind, before, after), refs in groups.items()
    ]
    return sorted(out, key=lambda c: _natural(c.refs[0]))


# ------------------------------------------------------------------ interfaces


def _diff_interfaces(old: HardwareProfile, new: HardwareProfile) -> list[InterfaceChange]:
    def key(i):
        return (i.type, i.connector or "")

    a = {key(i): ", ".join(i.signals) for i in old.interfaces}
    b = {key(i): ", ".join(i.signals) for i in new.interfaces}
    out = []
    for k in sorted(set(a) | set(b)):
        t, conn = k[0], k[1] or None
        if k not in a:
            out.append(InterfaceChange(type=t, connector=conn, kind="added", after=b[k]))
        elif k not in b:
            out.append(InterfaceChange(type=t, connector=conn, kind="removed", before=a[k]))
        elif a[k] != b[k]:
            out.append(
                InterfaceChange(type=t, connector=conn, kind="changed", before=a[k], after=b[k])
            )
    return out


def diff_profiles(old: HardwareProfile, new: HardwareProfile) -> ProfileDiff:
    return ProfileDiff(
        fields=_diff_fields(old, new),
        pins=_diff_pins(old, new),
        bom=_diff_bom(old, new),
        interfaces=_diff_interfaces(old, new),
    )
