"""'Label: value' lines in free text (README bullets, PDF text). Only catalog labels count,
so prose like 'Note: be careful' doesn't become a field."""

import re

from app.extractors.base import ExtractionResult, InputFile
from app.extractors.fields import make_field
from app.profile.catalog import is_known_unit
from app.profile.reading import read_value
from app.profile.schema import Method

_KV_LINE = re.compile(
    r"^\s*(?:[-*+•]\s+|\d+\.\s+)?\**_*(?P<label>[A-Za-z][^:*|\n]{1,48}?)_*\**\s*[:：]\s*\**"
    r"(?P<value>[^\n]{1,120}?)\**\s*$"
)


# "Weight - 0.4 kg", "Enclosure size – 120 x 80 mm": a spaced dash instead of a colon.
_DASH_LINE = re.compile(
    r"^\s*(?:[-*+•]\s+|\d+\.\s+)?(?P<label>[A-Za-z][^:*|\n–—]{1,48}?)\s+[-–—]\s+"
    r"(?P<value>[^\n]{0,60}\d[^\n]{0,60})\s*$"
)
_QUANTITY = re.compile(r"\d\s*(%\s?RH|[°µΩA-Za-z%][\w°/%Ω]{0,6})")


# Plain numbers worth keeping by their label: "Node address: 16", "Number of channels: 8".
_COUNT_LABEL = re.compile(
    r"\b(?:address|node id|slave id|channels?|ports?|number of|no\. of|parity|stop bits)\b", re.I
)


# "Note: do not exceed 28 V" is advice, not a value called "Note".
_REMARK = re.compile(
    r"\s*(?:notes?|warning|caution|danger|important|tips?|example|e\.g|fig(?:ure)?|table|step|"
    r"remarks?|attention)\b",
    re.I,
)


def is_quantity(text: str) -> bool:
    """The text states an amount of something: "±5 mV", "10 A / 250 VAC"."""
    m = read_value(text).measure
    if m is not None and m.unit is not None:
        return is_known_unit(m.unit)
    return any(is_known_unit(u) for u in _QUANTITY.findall(text))


def extract_kv_lines(
    file: InputFile,
    lines: list[str],
    res: ExtractionResult,
    *,
    locator_prefix: str = "",
    confidence: float = 0.8,
    method: Method = Method.TEXT_PATTERN,
    keep_unknown: bool = False,
) -> None:
    """keep_unknown: also keep "Label: 5 mV" lines whose label is not a known field, when
    the value is a real quantity. A requirement spec's own parameters matter."""
    for n, line in enumerate(lines, start=1):
        m = _KV_LINE.match(line)
        dash = None if m else _DASH_LINE.match(line)
        m = m or dash
        if not m:
            continue
        value = m.group("value").strip().strip("*_` ")
        if not value or _REMARK.match(m.group("label")):
            continue
        f = make_field(
            file,
            m.group("label").strip(),
            value,
            f"{locator_prefix}line={n}",
            method=method,
            confidence=confidence,
            catalog_only=dash is not None
            or not (
                keep_unknown
                and (
                    is_quantity(value)
                    or (
                        _COUNT_LABEL.search(m.group("label"))
                        and re.fullmatch(r"[\w ]{1,12}", value)
                    )
                )
            ),
            raw=line.strip(),
        )
        if f:
            res.fields.append(f)
