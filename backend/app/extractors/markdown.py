"""README / Markdown / plain text: title, pipe tables and 'Label: value' lines."""

import re

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.extractors.table_parsers import parse_tables
from app.extractors.tabular import Table
from app.extractors.text_patterns import extract_kv_lines
from app.profile.catalog import BY_KEY
from app.profile.schema import Method

_H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}")


def _split_row(line: str) -> list[str]:
    return [c.strip().strip("*`").strip() for c in line.strip().strip("|").split("|")]


def extract_markdown(
    file: InputFile, text: str | None = None, method: Method = Method.TEXT_PATTERN
) -> ExtractionResult:
    """text: parse this instead of the file (a vision-model transcript of a scanned page);
    method then marks every reading as made by that model."""
    res = ExtractionResult()
    if text is None:
        text = file.path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    # Title -> product name candidate. Low confidence: READMEs often title the repo instead.
    for n, line in enumerate(lines, start=1):
        m = _H1.match(line)
        if m and file.kind == "readme" and method == Method.TEXT_PATTERN:
            fd = BY_KEY["product.name"]
            title = m.group(1).strip()
            res.fields.append(
                RawField(
                    fd.key,
                    fd.label,
                    fd.category,
                    title,
                    title,
                    file.prov(f"line={n}", line, method=Method.TEXT_PATTERN, conf=0.6),
                    fd.required,
                )
            )
            break

    # Pipe tables
    i, t = 0, 0
    in_table_lines: set[int] = set()
    while i < len(lines):
        if _TABLE_ROW.match(lines[i]):
            start = i
            rows = []
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                if not _TABLE_SEP.match(lines[i]):
                    rows.append(_split_row(lines[i]))
                in_table_lines.add(i)
                i += 1
            t += 1
            table = Table(
                name=f"table {t}", rows=rows, locator_prefix=f"table={t};line={start + 1}"
            )
            parse_tables(file, table, res, method=method)
            continue
        i += 1

    # 'Label: value' lines outside tables
    other = ["" if n in in_table_lines else line for n, line in enumerate(lines)]
    extract_kv_lines(file, other, res, method=method)
    return res
