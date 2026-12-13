"""Turn a (label, value text) pair into a RawField using the catalog and unit parser."""

import re

from app.extractors.base import InputFile, RawField
from app.profile.catalog import FieldDef, match_label, slug, split_label_unit
from app.profile.schema import Measure, Method, Provenance
from app.profile.units import format_measure, measure_from_columns, parse_measure, to_canonical

_DIM_RE = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(?:x|×|\*)\s*(\d+(?:[.,]\d+)?)"
    r"(?:\s*(?:x|×|\*)\s*(\d+(?:[.,]\d+)?))?\s*([a-zA-Z]{1,3})?",
    re.I,
)


def parse_dimensions(text: str, default_unit: str | None = None) -> str | None:
    """'100 x 60 x 25 mm' / '10x6x2.5 cm' -> canonical '100 × 60 × 25 mm'."""
    m = _DIM_RE.search(text)
    if not m:
        return None
    unit = m.group(4) or default_unit or "mm"
    nums = [g for g in m.groups()[:3] if g]
    out = []
    for n in nums:
        v, u = to_canonical(float(n.replace(",", ".")), unit, "length")
        if u != "mm":
            return None
        out.append(f"{round(v, 6):g}")
    return " × ".join(out) + " mm"


def value_from_text(
    fd: FieldDef | None, text: str, unit_hint: str | None
) -> tuple[Measure | str | None, str]:
    """Returns (value, display). Text fields keep the text; measures are parsed."""
    text = text.strip()
    if not text:
        return None, ""
    if fd is not None and fd.kind == "text":
        return text, text
    if fd is not None and fd.kind == "dimensions":
        dims = parse_dimensions(text, unit_hint)
        return (dims, dims) if dims else (text, text)
    if fd is None and len(re.findall(r"[A-Za-z]{3,}", text)) > 1:
        # An unknown spec described in words ("Slow blink (1 Hz): normal operation") is a
        # description, not a measurement: reading it as "1 Hz" would throw the meaning away.
        return text, text
    dimension = fd.dimension if fd else None
    m = parse_measure(text, dimension=dimension, default_unit=unit_hint)
    if m is None or m.is_empty():
        return text, text
    return m, format_measure(m)


def make_field(
    file: InputFile,
    label: str,
    value_text: str,
    locator: str,
    *,
    unit_hint: str | None = None,
    method: Method = Method.DETERMINISTIC,
    confidence: float = 1.0,
    catalog_only: bool = False,
    raw: str | None = None,
    min_text: str | None = None,
    typ_text: str | None = None,
    max_text: str | None = None,
    conditions: str | None = None,
) -> RawField | None:
    clean_label, label_unit = split_label_unit(label)
    unit_hint = unit_hint or label_unit
    fd = match_label(clean_label)
    if fd is None and catalog_only:
        return None
    if not clean_label:
        return None

    if any(x and x.strip() for x in (min_text, typ_text, max_text)):
        m = measure_from_columns(
            min_text, typ_text, max_text, unit_hint, fd.dimension if fd else None
        )
        if m is None:
            return None
        value, display = m, format_measure(m)
    else:
        value, display = value_from_text(fd, value_text, unit_hint)
    if value is None:
        return None

    prov: Provenance = file.prov(
        locator, raw or f"{label}: {value_text}".strip(), method=method, conf=confidence
    )
    if fd is not None:
        return RawField(
            fd.key, fd.label, fd.category, value, display, prov, fd.required, conditions or None
        )
    return RawField(
        f"spec.{slug(clean_label)}",
        clean_label,
        "other",
        value,
        display,
        prov,
        conditions=conditions or None,
    )
