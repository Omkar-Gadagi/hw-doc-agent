"""Engineering cross-checks: values that are each sourced correctly but cannot all be
true together, or that the bill of materials does not support.

A file-by-file extractor can be perfectly faithful and still publish nonsense: "2 W max"
next to "160 mA at 24 V", or a 2.5 kV isolation rating on a board with no isolator. These
checks are what a hardware reviewer would do first. They never change a value; they add
`engineering_check` warnings that Gate 1 shows next to the fields involved.
"""

import re

from app.profile.schema import BomLine, ExtractionWarning, HardwareProfile, Measure

CODE = "engineering_check"


def _m(profile: HardwareProfile, key: str) -> Measure | None:
    f = profile.fields.get(key)
    return f.value if f is not None and isinstance(f.value, Measure) else None


def _hi(m: Measure | None) -> float | None:
    if m is None:
        return None
    return m.max if m.max is not None else m.typ


def _lo(m: Measure | None) -> float | None:
    if m is None:
        return None
    return m.min if m.min is not None else m.typ


def _v(x: float, unit: str) -> str:
    return f"{x:.4g} {unit}"


def _warn(message: str, fields: list[str]) -> ExtractionWarning:
    return ExtractionWarning(code=CODE, message=message, fields=fields)


def _source(profile: HardwareProfile, key: str) -> str:
    f = profile.fields.get(key)
    if f is None or not f.observations:
        return ""
    return f.observations[0].source.file_name


# ------------------------------------------------------------------ power


_AT_VOLTS = re.compile(r"\bat\s*(\d+(?:\.\d+)?)\s*V", re.I)


def power_budget(p: HardwareProfile) -> list[ExtractionWarning]:
    power, vin, iin = (
        _m(p, "power.consumption"),
        _m(p, "power.input_voltage"),
        _m(p, "power.input_current"),
    )
    p_max, i_max = _hi(power), _hi(iin)
    if p_max is None or i_max is None or vin is None:
        return []
    cond = p.fields["power.input_current"].conditions or ""
    supply = f"{p.fields['power.input_voltage'].conditions or ''} {cond}"
    if re.search(r"\bAC\b|RMS", supply):
        return []  # volts x amps is not watts on AC (power factor)
    at = _AT_VOLTS.search(cond)
    # With no voltage stated, the highest input current belongs to the lowest input voltage:
    # only a current that is too high even there is a contradiction.
    volts = float(at.group(1)) if at else (_lo(vin) or _hi(vin))
    if volts is None:
        return []
    watts = volts * i_max
    if watts <= p_max * 1.1:
        return []
    return [
        _warn(
            f"Power does not add up: input current {_v(i_max * 1000, 'mA')} at "
            f"{_v(volts, 'V')} is {_v(watts, 'W')}, but power consumption is "
            f"{_v(p_max, 'W')} max. One of them is wrong, or the current is a peak / inrush "
            "value: say which before publishing both.",
            ["power.consumption", "power.input_current"],
        )
    ]


_TVS = re.compile(
    r"^(SMBJ|SMAJ|SMCJ|SMDJ|SMF|SM6T|P6SMB|P6KE|P4KE|1\.5KE|5KP|SMLJ)(\d+(?:\.\d+)?)", re.I
)
# Families whose number is the breakdown voltage; stand-off is about 0.855 x that.
_TVS_BY_BREAKDOWN = {"P6SMB", "P6KE", "P4KE", "1.5KE", "SM6T"}


def tvs_standoff(line: BomLine) -> float | None:
    for text in (line.mpn, line.value):
        m = _TVS.match((text or "").strip())
        if m:
            v = float(m.group(2))
            return round(v * 0.855, 1) if m.group(1).upper() in _TVS_BY_BREAKDOWN else v
    return None


def input_tvs(p: HardwareProfile) -> list[ExtractionWarning]:
    v_max = _hi(_m(p, "power.input_voltage"))
    if v_max is None:
        return []
    out = []
    for b in p.bom:
        if b.dnp:
            continue
        desc = (b.description or "").lower()
        standoff = tvs_standoff(b)
        if standoff is None or not ("tvs" in desc or "transient" in desc or "protect" in desc):
            continue
        if "input" not in desc and "power" not in desc and "vin" not in desc:
            continue
        refs = ", ".join(b.refs)
        name = b.mpn or b.value
        if standoff < v_max:
            out.append(
                _warn(
                    f"Input TVS {refs} ({name}, stand-off {_v(standoff, 'V')}) is below the "
                    f"rated maximum input of {_v(v_max, 'V')}: it will conduct inside the "
                    "rated range. Either the TVS or the input rating is wrong.",
                    ["power.input_voltage"],
                )
            )
        elif standoff < v_max * 1.05:
            out.append(
                _warn(
                    f"Input TVS {refs} ({name}) has a stand-off of {_v(standoff, 'V')}, the same "
                    f"as the rated maximum input of {_v(v_max, 'V')}: no margin for supply "
                    "tolerance. Check whether the maximum input should be derated or the TVS "
                    "raised, and what surge level the input really survives.",
                    ["power.input_voltage"],
                )
            )
    return out


_RANGE_V = re.compile(r"(\d+(?:\.\d+)?)\s*V?\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*V", re.I)
_REGULATOR = re.compile(r"buck|boost|regulator|ldo|dc[- ]?dc|converter", re.I)


def regulator_range(p: HardwareProfile) -> list[ExtractionWarning]:
    vin = _m(p, "power.input_voltage")
    lo, hi = _lo(vin), _hi(vin)
    if lo is None or hi is None:
        return []
    out = []
    for b in p.bom:
        desc = b.description or ""
        if b.dnp or not _REGULATOR.search(desc):
            continue
        m = _RANGE_V.search(desc)
        if not m:
            continue
        r_lo, r_hi = float(m.group(1)), float(m.group(2))
        if r_hi < 12:  # a low-voltage rail regulator, not the input stage
            continue
        if hi > r_hi or lo < r_lo:
            out.append(
                _warn(
                    f"Input range {_v(lo, 'V')} to {_v(hi, 'V')} is outside the input range of "
                    f"{', '.join(b.refs)} ({b.mpn or b.value}, {r_lo:g}-{r_hi:g} V per the BOM).",
                    ["power.input_voltage"],
                )
            )
    return out


# ------------------------------------------------------------------ isolation

_ISOLATOR = re.compile(r"isolat|transformer|optocoupler|opto-coupler|photocoupler", re.I)
_ISOLATOR_PN = re.compile(
    r"^(ISO\d|ISOW|ADUM|ADM2\d{3}|ADM3\d{3}E?W|Si8[4-9]|Si86|MAX1448|MAX2250|MAX1493|MAX1494|"
    r"LTM28|LTM2881|THV|B0505|B1205|B2405|R05P|R1S|R1D|NXE|NME|MTE|CME|ROE|RKZ|IL\d|HCPL|TLP|PC817)",
    re.I,
)


def isolation(p: HardwareProfile) -> list[ExtractionWarning]:
    claims = []
    if "protection.isolation" in p.fields and p.fields["protection.isolation"].value is not None:
        src = _source(p, "protection.isolation")
        claims.append(f"an isolation rating ({p.fields['protection.isolation'].display}, {src})")
    # A pin called GND_ISO alone is a name, not a rating: only a rated claim is checked
    # (once the rating is left out at Gate 1 the finding goes away).
    iso_pins = sorted({f"{x.connector}.{x.signal}" for x in p.pins if "ISO" in x.signal.upper()})
    if claims and iso_pins:
        claims.append(f"isolated signals ({', '.join(iso_pins)})")
    if not claims or not p.bom:
        return []
    for b in p.bom:
        if b.dnp:
            continue
        if _ISOLATOR.search(b.description or "") or _ISOLATOR_PN.match((b.mpn or "").strip()):
            return []
    return [
        _warn(
            f"The files claim {' and '.join(claims)}, but the BOM has no isolator, isolated "
            "transceiver or isolated DC-DC converter. Confirm the board is really isolated "
            "before publishing an isolation rating.",
            ["protection.isolation"] if "protection.isolation" in p.fields else [],
        )
    ]


# ------------------------------------------------------------------ ranges


def temperature_ranges(p: HardwareProfile) -> list[ExtractionWarning]:
    out = []
    op = _m(p, "environmental.operating_temperature")
    st = _m(p, "environmental.storage_temperature")
    known = op and st and None not in (_lo(op), _hi(op), _lo(st), _hi(st))
    if known and (_lo(st) > _lo(op) or _hi(st) < _hi(op)):  # type: ignore[operator, arg-type]
        out.append(
            _warn(
                "Storage temperature range is narrower than the operating range: a unit "
                "can always be stored where it can run.",
                ["environmental.operating_temperature", "environmental.storage_temperature"],
            )
        )
    if op is None or _lo(op) is None or _hi(op) is None:
        return out
    for key, f in p.fields.items():
        if not (
            key.startswith("component.") and key.endswith("environmental.operating_temperature")
        ):
            continue
        c = f.value
        if not isinstance(c, Measure) or _lo(c) is None or _hi(c) is None:
            continue
        if _lo(c) > _lo(op) or _hi(c) < _hi(op):  # type: ignore[operator]
            part = key.split(".")[1]
            out.append(
                _warn(
                    f"{part} is rated {_v(_lo(c), '°C')} to {_v(_hi(c), '°C')} "  # type: ignore[arg-type]
                    f"({_source(p, key)}), narrower than the product's operating range of "
                    f"{_v(_lo(op), '°C')} to {_v(_hi(op), '°C')}.",  # type: ignore[arg-type]
                    ["environmental.operating_temperature", key],
                )
            )
    return out


def component_rates(p: HardwareProfile) -> list[ExtractionWarning]:
    out = []
    rs485 = _hi(_m(p, "interface.rs485.baud_rate"))
    can = _hi(_m(p, "interface.can.bitrate"))
    for key, f in p.fields.items():
        if not (key.startswith("component.") and key.endswith(".interface.data_rate")):
            continue
        part = key.split(".")[1]
        limit = _hi(f.value if isinstance(f.value, Measure) else None)
        line = next((b for b in p.bom if _norm(b.mpn or "").startswith(_norm(part)[:7])), None)
        desc = (line.description or "").lower() if line else ""
        product_rate, what = (
            (rs485, "RS485") if "485" in desc else (can, "CAN") if "can" in desc else (None, "")
        )
        if limit is None or product_rate is None or product_rate <= limit:
            continue
        out.append(
            _warn(
                f"The product claims {what} up to {product_rate / 1000:g} kbps, but {part} is "
                f"rated for {limit / 1000:g} kbps ({_source(p, key)}).",
                [key],
            )
        )
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def processor_matches_bom(p: HardwareProfile) -> list[ExtractionWarning]:
    f = p.fields.get("processor.mcu")
    if f is None or not f.display:
        return []
    mcus = [
        b
        for b in p.bom
        if not b.dnp
        and re.search(r"\bmcu\b|microcontroller|processor|\bsoc\b", b.description or "", re.I)
    ]
    if not mcus:
        return []
    # "NXP S32K144, Cortex-M4F" names the part after the maker, and order codes put letters
    # before the family name (FS32K144...): compare each part-like word, anywhere in the code.
    names = [n for w in re.split(r"[\s,;/()]+", f.display) if len(n := _norm(w)) >= 5]
    names = [n for n in names if re.search(r"\d", n) and not n.startswith("CORTEX")]
    names = names or [_norm(f.display.split()[0])]
    codes = [_norm(b.mpn or b.value or "") for b in mcus]
    if any(n[:8] in c or (len(c) >= 5 and c[:8] in n) for n in names for c in codes):
        return []
    parts = ", ".join(f"{', '.join(b.refs)} {b.mpn or b.value}" for b in mcus)
    return [
        _warn(
            f"Processor '{f.display}' ({_source(p, 'processor.mcu')}) does not match the BOM "
            f"({parts}).",
            ["processor.mcu"],
        )
    ]


_VIN_PIN = re.compile(r"^\+?(VIN|V_IN|VIN\+|PWR_IN|VSUPPLY|V\+|VCC_IN|24V|12V)$", re.I)


def input_pin_voltage(p: HardwareProfile) -> list[ExtractionWarning]:
    vin = _m(p, "power.input_voltage")
    if vin is None or _hi(vin) is None:
        return []
    out = []
    for pin in p.pins:
        if not _VIN_PIN.match(pin.signal.strip()) or pin.voltage is None:
            continue
        hi = _hi(pin.voltage)
        if hi is not None and abs(hi - _hi(vin)) > 0.01 * max(1.0, abs(hi)):  # type: ignore[operator]
            out.append(
                _warn(
                    f"{pin.connector} pin {pin.pin} ({pin.signal}) is rated up to "
                    f"{_v(hi, 'V')} in {pin.source.file_name}, but the input voltage is "
                    f"{_v(_hi(vin), 'V')} max.",  # type: ignore[arg-type]
                    ["power.input_voltage"],
                )
            )
    return out


CHECKS = (
    power_budget,
    input_tvs,
    regulator_range,
    isolation,
    temperature_ranges,
    component_rates,
    processor_matches_bom,
    input_pin_voltage,
)


def engineering_checks(profile: HardwareProfile) -> list[ExtractionWarning]:
    out: list[ExtractionWarning] = []
    for check in CHECKS:
        try:
            out += check(profile)
        except Exception as exc:  # a check must never break extraction
            out.append(ExtractionWarning(code="check_error", message=f"{check.__name__}: {exc}"))
    return out


def refresh(profile: HardwareProfile) -> None:
    """Re-run the checks in place (after Gate 1 decisions change values)."""
    profile.warnings = [w for w in profile.warnings if w.code != CODE] + engineering_checks(profile)
