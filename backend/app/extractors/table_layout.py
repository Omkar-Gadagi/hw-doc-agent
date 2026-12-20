"""Workbook diagnostics preserve coordinates and never evaluate formulas."""

from openpyxl import load_workbook


def inspect_workbook(path) -> list[tuple[str, str, str]]:
    diagnostics = []
    formulas = load_workbook(path, read_only=True, data_only=False)
    cached = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in formulas:
            for row in sheet:
                for cell in row:
                    if cell.data_type == "f" and cached[sheet.title][cell.coordinate].value is None:
                        diagnostics.append(
                            (
                                "formula_without_cache",
                                f"Formula {cell.coordinate} has no cached value",
                                f"sheet={sheet.title};cell={cell.coordinate}",
                            )
                        )
            if sheet.sheet_state != "visible":
                diagnostics.append(
                    ("hidden_sheet", "Hidden worksheet was included", f"sheet={sheet.title}")
                )
    finally:
        formulas.close()
        cached.close()
    return diagnostics


def resolve_merged_headers(ws, rows):
    """Propagate only short header labels above a numeric/data row.

    Data values in merged cells remain at their original anchor. This avoids inventing
    repeated specifications and quantities in the surrounding rows.
    """
    for area in ws.merged_cells.ranges:
        value = ws.cell(area.min_row, area.min_col).value
        if not isinstance(value, str) or len(value) > 40 or any(c.isdigit() for c in value):
            continue
        if area.min_row > 25 or area.max_row >= len(rows):
            continue
        # Horizontal section titles must not be turned into duplicate column headers.
        if area.min_row == area.max_row:
            continue
        for row in range(area.min_row, area.max_row + 1):
            for col in range(area.min_col, area.max_col + 1):
                if row <= len(rows) and col <= len(rows[row - 1]):
                    rows[row - 1][col - 1] = str(value)
    return rows
