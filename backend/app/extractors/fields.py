"""Turn a (label, value text) pair into a RawField using the catalog and unit parser."""

import re

from app.extractors.base import InputFile, RawField
from app.profile.catalog import FieldDef, match_label, slug, split_label_unit
from app.profile.reading import normalize, plain_unit, read_value
from app.profile.schema import Measure, Method, Provenance
from app.profile.units import format_measure, measure_from_columns, to_canonical

_DIM_RE = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(?:x|×|\*)\s*(\d+(?:[.,]\d+)?)"
    r"(?:\s*(?:x|×|\*)\s*(\d+(?:[.,]\d+)?))?\s*([a-zA-Z]{1,3})?",
    re.I,
)


# Cells that say "nothing here": never a value, so the field stays missing (and is asked).
_NO_VALUE = {
    "-", "--", "---", "–", "—", "n/a", "na", "n.a", "nil", "tbd", "tba", "tbc", "to be decided",
    "to be defined", "to be confirmed", "not available", "not applicable", "?", "xx", "xxx",
}  # fmt: skip


def parse_dimensions(text: str, default_unit: str | None = None) -> str | None:
    """'100 x 60 x 25 mm' / '10x6x2.5 cm' -> canonical '100 × 60 × 25 mm'."""
    text = normalize(text)
    # "90 (L) x 70 (W) x 32 (H) mm", "L90 x W70 x H32 mm", "90mm x 70mm x 32mm"
    text = re.sub(r"\(\s*(?:L|W|H|D|length|width|height|depth)\s*\)", " ", text, flags=re.I)
    text = re.sub(r"\b[LWHD]\s*[:=]?\s*(?=\d)", "", text)
    text = re.sub(r"(?<=\d)\s*[LWHD]\b", "", text)
    units = set(re.findall(r"(?<=\d)\s*(mm|cm|inch|in|m)\b", text, re.I))
    if len({u.lower() for u in units}) == 1:
        unit_all = units.pop()
        text = re.sub(r"(?<=\d)\s*(?:mm|cm|inch|in|m)\b", "", text, flags=re.I)
        default_unit = unit_all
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
    value, display, _ = value_and_note(fd, text, unit_hint)
    return value, display


def value_and_note(
    fd: FieldDef | None, text: str, unit_hint: str | None
) -> tuple[Measure | str | None, str, str | None]:
    """value_from_text plus what the text says besides the value ("at 24 V", "AC"), which
    is printed with it as its condition. Text that can't be read fully stays as written."""
    text = text.strip()
    if not text or text.lower().strip(" .") in _NO_VALUE:
        return None, "", None
    if fd is not None and fd.kind == "text":
        return text, text, None
    if fd is not None and fd.kind == "dimensions":
        dims = parse_dimensions(text, unit_hint)
        return (dims, dims, None) if dims else (text, text, None)
    if fd is None and len(re.findall(r"[A-Za-z]{3,}", text)) > 1:
        # An unknown spec described in words ("Slow blink (1 Hz): normal operation") is a
        # description, not a measurement: reading it as "1 Hz" would throw the meaning away.
        return text, text, None
    r = read_value(text, dimension=fd.dimension if fd else None, default_unit=unit_hint)
    if r.measure is None or r.measure.is_empty() or (fd is None and r.note):
        unit = unit_hint if unit_hint and re.fullmatch(r"[-+±\d\s.,/]+", text) else None
        text = f"{text} {unit}" if unit else text  # "12/24" in a table with a V column
        return text, text, None
    return r.measure, format_measure(r.measure), r.note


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
        if m is not None:
            value, display = m, format_measure(m)
            # "V AC" in the unit column or "230 VAC" in a cell: AC must not get lost.
            kinds = [plain_unit(unit_hint)[1]] if unit_hint else []
            for x in (min_text, typ_text, max_text):
                if x and (r := read_value(x, default_unit=unit_hint)).measure is not None:
                    kinds.append(r.note)
            for kind in dict.fromkeys(k for k in kinds if k):
                if kind.lower() not in (conditions or "").lower():
                    conditions = f"{kind}; {conditions}" if conditions else kind
        else:
            # A cell that is not a plain number ("see note 2"): keep the row in words.
            cells = (("min", min_text), ("typ", typ_text), ("max", max_text))
            said = [
                f"{k} {v.strip()}" for k, v in cells if v and v.strip().lower() not in _NO_VALUE
            ]
            if not said:
                return None
            value = display = ", ".join(said) + (f" {unit_hint}" if unit_hint else "")
    else:
        value, display, note = value_and_note(fd, value_text, unit_hint)
        if note and note.lower() not in (conditions or "").lower():
            conditions = f"{note}; {conditions}" if conditions else note
    if value is None:
        return None
    # "Humidity (non-condensing) | 10 | 90": the label is replaced by the field's own name,
    # so the limit it states moves to the conditions.
    if (
        fd is not None
        and re.search(r"non[\s-]*condensing", label, re.I)
        and "condensing" not in (conditions or "").lower()
    ):
        conditions = f"non-condensing; {conditions}" if conditions else "non-condensing"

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
