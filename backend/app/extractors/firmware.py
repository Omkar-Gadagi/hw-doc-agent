"""Firmware configuration: JSON, YAML, TOML, INI/CFG and C headers (#define).

Every setting is kept as `firmware.config.<path>` (feeds release notes / config docs later),
and settings that match the catalog (baud rates, firmware version, HW revision) also
become product fields.
"""

import configparser
import json
import re
import tomllib
from typing import Any

import yaml

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.profile.catalog import match_config_key, normalize_config_key
from app.profile.schema import Measure
from app.profile.units import format_measure, parse_measure

MAX_SETTINGS = 300

_DEFINE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s+(.+?)\s*(?://.*|/\*.*)?$")
_C_INT = re.compile(r"^\(?\s*([-+]?(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?))\s*[uUlLfF]*\s*\)?$")


def _flatten(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += _flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list) and all(not isinstance(v, dict | list) for v in obj):
        out.append((prefix, ", ".join(str(v) for v in obj)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _flatten(v, f"{prefix}[{i}]")
    else:
        out.append((prefix, obj))
    return out


def _load(file: InputFile) -> list[tuple[str, Any, str]]:
    """Return (path, value, line-or-key locator)."""
    ext = file.path.suffix.lower()
    text = file.path.read_text(encoding="utf-8", errors="replace")
    if ext == ".json":
        return [(k, v, f"key={k}") for k, v in _flatten(json.loads(text))]
    if ext in {".yaml", ".yml"}:
        data = yaml.safe_load(text)
        return [(k, v, f"key={k}") for k, v in _flatten(data or {})]
    if ext == ".toml":
        return [(k, v, f"key={k}") for k, v in _flatten(tomllib.loads(text))]
    if ext in {".ini", ".cfg", ".conf"}:
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_string(text if text.lstrip().startswith("[") else "[default]\n" + text)
        rows = []
        for section in cp.sections():
            for k, v in cp.items(section):
                path = k if section == "default" else f"{section}.{k}"
                rows.append((path, v, f"key={path}"))
        return rows
    if ext in {".h", ".hpp", ".dts"}:
        rows = []
        for n, line in enumerate(text.splitlines(), start=1):
            m = _DEFINE.match(line)
            if m:
                rows.append((m.group(1), m.group(2), f"line={n}"))
        return rows
    raise ValueError(f"Unsupported config format: {ext}")


def _coerce(v: Any) -> Any:
    """C literals and quoted strings -> Python values."""
    if isinstance(v, str):
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] == '"':
            return s[1:-1]
        m = _C_INT.match(s)
        if m:
            num = m.group(1)
            return (
                int(num, 16)
                if num.lower().startswith("0x")
                else (float(num) if "." in num else int(num))
            )
        if s.lower() in {"true", "false"}:
            return s.lower() == "true"
    return v


def extract_firmware(file: InputFile) -> ExtractionResult:
    res = ExtractionResult()
    try:
        rows = _load(file)
    except Exception as exc:
        res.warn("unreadable_file", f"Could not parse config: {exc}", file)
        return res
    if len(rows) > MAX_SETTINGS:
        res.warn("too_many_settings", f"Only the first {MAX_SETTINGS} settings were kept", file)
        rows = rows[:MAX_SETTINGS]

    for path, raw_value, locator in rows:
        value = _coerce(raw_value)
        if value is None or value == "":
            continue
        raw = f"{path} = {raw_value}"
        prov = file.prov(locator, raw)
        display = str(value)

        res.fields.append(
            RawField(
                key=f"firmware.config.{normalize_config_key(path)}",
                label=path,
                category="firmware_config",
                value=value if isinstance(value, bool | int | float) else str(value),
                display=display,
                source=prov,
            )
        )

        fd = match_config_key(path)
        if fd is None:
            continue
        if fd.kind == "text":
            res.fields.append(
                RawField(fd.key, fd.label, fd.category, str(value), str(value), prov, fd.required)
            )
            continue
        default_unit = "bps" if fd.dimension == "data_rate" else None
        m: Measure | None = (
            Measure(typ=float(value), unit=default_unit)
            if isinstance(value, int | float) and not isinstance(value, bool) and default_unit
            else parse_measure(str(value), dimension=fd.dimension, default_unit=default_unit)
        )
        if m is not None and not m.is_empty():
            res.fields.append(
                RawField(fd.key, fd.label, fd.category, m, format_measure(m), prov, fd.required)
            )
    return res
