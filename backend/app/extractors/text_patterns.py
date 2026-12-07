"""'Label: value' lines in free text (README bullets, PDF text). Only catalog labels count,
so prose like 'Note: be careful' doesn't become a field."""

import re

from app.extractors.base import ExtractionResult, InputFile
from app.extractors.fields import make_field
from app.profile.schema import Method

_KV_LINE = re.compile(
    r"^\s*(?:[-*+•]\s+|\d+\.\s+)?\**_*(?P<label>[A-Za-z][^:*|\n]{1,48}?)_*\**\s*[:：]\s*\**"
    r"(?P<value>[^\n]{1,120}?)\**\s*$"
)


def extract_kv_lines(
    file: InputFile,
    lines: list[str],
    res: ExtractionResult,
    *,
    locator_prefix: str = "",
    confidence: float = 0.8,
    method: Method = Method.TEXT_PATTERN,
) -> None:
    for n, line in enumerate(lines, start=1):
        m = _KV_LINE.match(line)
        if not m:
            continue
        value = m.group("value").strip().strip("*_` ")
        if not value:
            continue
        f = make_field(
            file,
            m.group("label").strip(),
            value,
            f"{locator_prefix}line={n}",
            method=method,
            confidence=confidence,
            catalog_only=True,
            raw=line.strip(),
        )
        if f:
            res.fields.append(f)
