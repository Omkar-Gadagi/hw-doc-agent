"""PDF datasheets and documents via PyMuPDF: ruled tables (find_tables) and 'Label: value'
text lines outside those tables.

Scanned PDFs (no text layer) are flagged for OCR / the vision model in Phase 4.
A Docling backend can replace this later for complex layouts; the output contract
(ExtractionResult with page/table/row locators) stays the same.
"""

import pymupdf

from app.extractors.base import ExtractionResult, InputFile, cell
from app.extractors.table_parsers import parse_table
from app.extractors.tabular import Table
from app.extractors.text_patterns import extract_kv_lines

MAX_PAGES = 200


def extract_pdf(
    file: InputFile, *, allow_pins: bool = True, allow_bom: bool = True
) -> tuple[ExtractionResult, bool]:
    """Returns (result, has_text_layer)."""
    res = ExtractionResult()
    try:
        doc = pymupdf.open(file.path)
    except Exception as exc:
        res.warn("unreadable_file", f"Could not open PDF: {exc}", file)
        return res, True

    has_text = False
    with doc:
        if doc.page_count > MAX_PAGES:
            res.warn("pdf_truncated", f"Only the first {MAX_PAGES} pages were read", file)
        for pno in range(min(doc.page_count, MAX_PAGES)):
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
                parse_table(file, table, res, allow_pins=allow_pins, allow_bom=allow_bom)

            lines: list[str] = []
            for block in page.get_text("blocks"):
                x0, y0, x1, y1, text = block[:5]
                if any(pymupdf.Rect(x0, y0, x1, y1).intersects(r) for r in table_rects):
                    continue
                lines.extend(text.splitlines())
            extract_kv_lines(file, lines, res, locator_prefix=f"{page_label};", confidence=0.8)

    if not has_text:
        res.warn(
            "no_text_layer",
            "PDF has no text layer (scanned?). It will be read with OCR / vision in Phase 4.",
            file,
        )
    return res, has_text
