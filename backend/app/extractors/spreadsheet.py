from app.extractors.base import ExtractionResult, InputFile
from app.extractors.table_parsers import parse_tables
from app.extractors.tabular import read_tables


def extract_spreadsheet(file: InputFile) -> ExtractionResult:
    res = ExtractionResult()
    try:
        tables = read_tables(file.path)
    except Exception as exc:
        res.warn(
            "unreadable_file",
            "Could not open it: the file is damaged, password-protected or not a real "
            f"{file.path.suffix} file ({type(exc).__name__}).",
            file,
        )
        return res
    for table in tables:
        parse_tables(
            file,
            table,
            res,
            # Spec sheets: any row "label | value" is useful; elsewhere only known fields.
            kv_catalog_only=file.kind != "spec_sheet",
        )
    if file.path.suffix.lower() in {".xlsx", ".xlsm"}:
        from app.extractors.table_layout import inspect_workbook

        for code, message, locator in inspect_workbook(file.path):
            res.warn(code, message, file, locator)
    return res
