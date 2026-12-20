"""PDF datasheets and documents via PyMuPDF: ruled tables (find_tables) and 'Label: value'
text lines outside those tables.

Scanned PDFs (no text layer) are flagged for OCR / the vision model in Phase 4.
A Docling backend can replace this later for complex layouts; the output contract
(ExtractionResult with page/table/row locators) stays the same.
"""

import re

import pymupdf

from app.extractors.base import ExtractionResult, InputFile, cell
from app.extractors.pictures import large_pdf_pictures
from app.extractors.sentences import extract_sentences
from app.extractors.table_parsers import parse_table, parse_tables
from app.extractors.tabular import Table, find_header
from app.extractors.text_patterns import extract_kv_lines
from app.extractors.wordhtml import is_document_control
from app.profile.schema import Method

MAX_PAGES = 200


def _line_above(page: pymupdf.Page, rect: pymupdf.Rect) -> str:
    """The text line just above a table, usually its title."""
    best = ("", 40.0)  # text, distance in points
    for b in page.get_text("blocks"):
        gap = rect.y0 - b[3]
        if -2 <= gap < best[1] and b[4].strip() and b[0] < rect.x1 and b[2] > rect.x0:
            best = (" ".join(b[4].split()), gap)
    return best[0][-160:]


def first_page_text(path) -> str:
    try:
        with pymupdf.open(path) as doc:
            return doc[0].get_text("text") if doc.page_count else ""
    except Exception:
        return ""


def loose_tables(page: pymupdf.Page, ruled: list[pymupdf.Rect]) -> list[tuple[list, bool]]:
    """Tables drawn without lines: text set in columns. Returns (rows, sure) per run of
    rows; sure is False when a cell had to be placed under a heading by its position."""
    lines: dict[int, list] = {}
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        if not any(pymupdf.Rect(x0, y0, x1, y1).intersects(r) for r in ruled):
            lines.setdefault(round((y0 + y1) / 2 / 3), []).append((x0, x1, word, y1 - y0))
    split: list[list[tuple[float, float, str]]] = []
    for key in sorted(lines):
        cells: list[tuple[float, float, str]] = []
        for x0, x1, word, height in sorted(lines[key]):
            if cells and x0 - cells[-1][1] < height * 0.9:
                cells[-1] = (cells[-1][0], x1, f"{cells[-1][2]} {word}")
            else:
                cells.append((x0, x1, word))
        split.append(cells)

    out: list[tuple[list, bool]] = []
    i = 0
    while i < len(split):
        if len(split[i]) < 2:
            i += 1
            continue
        j = i
        while j < len(split) and len(split[j]) >= 2:
            j += 1
        run, i = split[i:j], j
        head = run[0]
        if len(head) < 3 or find_header(Table("", [[c[2] for c in head]], "")) is None:
            out.append(([[c[2] for c in r] for r in run], True))
            continue
        rows, sure = [[c[2] for c in head]], True
        for r in run[1:]:
            row = [""] * len(head)
            for x0, x1, text in r:
                k = min(
                    range(len(head)),
                    key=lambda n: min(
                        abs(x0 - head[n][0]), abs((x0 + x1) / 2 - (head[n][0] + head[n][1]) / 2)
                    ),
                )
                row[k] = f"{row[k]} {text}".strip()
            sure = sure and len(r) == len(head) and all(row)
            rows.append(row)
        out.append((rows, sure))
    return out


def extract_pdf(
    file: InputFile, *, allow_pins: bool = True, allow_bom: bool = True, max_pages: int = MAX_PAGES
) -> tuple[ExtractionResult, bool]:
    """Returns (result, has_text_layer)."""
    res = ExtractionResult()
    try:
        doc = pymupdf.open(file.path)
    except Exception as exc:
        res.warn(
            "unreadable_file", f"Could not open it: damaged file ({type(exc).__name__}).", file
        )
        return res, True
    if doc.needs_pass:
        doc.close()
        res.warn("unreadable_file", "This PDF has a password: save a copy without it.", file)
        return res, True

    has_text = False
    last_header: list[str] | None = None  # of the table that ended the previous page
    with doc:
        if doc.page_count > max_pages:
            res.warn("pdf_truncated", f"Only the first {max_pages} pages were read", file)
        for pno in range(min(doc.page_count, max_pages)):
            page = doc[pno]
            page_label = f"page={pno + 1}"
            if page.get_text("text").strip():
                has_text = True

            table_rects = []
            try:
                found = page.find_tables()
                tables = list(found.tables)
            except Exception:  # table detection is best-effort
                tables = []
            for t_idx, t in enumerate(tables, start=1):
                table_rects.append(pymupdf.Rect(t.bbox))
                rows = [[cell(c) for c in row] for row in t.extract()]
                table = Table(
                    name=f"page {pno + 1} table {t_idx}",
                    rows=rows,
                    locator_prefix=f"{page_label};table={t_idx}",
                )
                header = find_header(table)
                if header is not None:
                    last_header = table.rows[header.row_index]
                elif t_idx == 1 and last_header and rows and len(rows[0]) == len(last_header):
                    # A long table running over the page: its columns are named one page back.
                    table.rows, table.offset = [last_header, *rows], -1
                elif rows:
                    last_header = None
                if is_document_control(rows):
                    continue
                table.title = _line_above(page, table_rects[-1])
                parse_tables(
                    file,
                    table,
                    res,
                    allow_pins=allow_pins,
                    allow_bom=allow_bom,
                    keep_unknown=allow_pins,
                )

            for n, (rows, sure) in enumerate(loose_tables(page, table_rects), start=1):
                part = ExtractionResult()
                table = Table(f"page {pno + 1} list {n}", rows, f"{page_label};list={n}")
                how = {"allow_pins": allow_pins, "allow_bom": allow_bom}
                parse_table(file, table, part, keep_unknown=allow_pins, **how)
                if not sure:  # columns judged by position: an engineer confirms the values
                    for f in part.fields:
                        f.source = f.source.model_copy(
                            update={"method": Method.SENTENCE, "confidence": 0.6}
                        )
                    if part.pins or part.bom:
                        part.pins, part.bom = [], []
                        res.warn(
                            "unrecognized_table",
                            f"A pin or parts list on page {pno + 1} has no ruling lines and "
                            "empty cells, so its columns are not certain. It was not read: "
                            "upload it as Excel or Word.",
                            file,
                            page_label,
                        )
                res.extend(part)

            lines: list[str] = []
            for block in page.get_text("blocks"):
                x0, y0, x1, y1, text = block[:5]
                if any(pymupdf.Rect(x0, y0, x1, y1).intersects(r) for r in table_rects):
                    continue
                text = text.replace("ﬁ", "fi").replace("ﬂ", "fl")
                lines.extend([*text.splitlines(), ""])
            extract_kv_lines(
                file,
                lines,
                res,
                locator_prefix=f"{page_label};",
                confidence=0.8,
                keep_unknown=allow_pins,
            )
            if allow_pins:  # the product's own document, not a chip datasheet
                prose = re.sub(r"(?<![.:;])\n(?=\S)", " ", "\n".join(lines))
                extract_sentences(file, prose, res, page_label)
            for extracted in res.fields:
                if extracted.source.locator.startswith(page_label + ";") or (
                    extracted.source.locator == page_label
                ):
                    boxes = page.search_for(extracted.source.raw_text)
                    if len(boxes) == 1:
                        extracted.source.coordinates["bbox"] = list(boxes[0])

        shown = large_pdf_pictures(doc) if has_text and allow_pins else []
    if shown:
        res.warn(
            "pictures_not_read",
            f"Page {', '.join(map(str, shown[:8]))}: the picture there was NOT read. If it is a "
            "wiring diagram, add its connections as a table"
            " (Wire No., From, To, Colour) in Excel or Word.",
            file,
        )

    if not has_text:
        res.warn(
            "no_text_layer",
            "This PDF is a scan (pictures, no text). Run Analyze images, then confirm its values.",
            file,
        )
    return res, has_text
