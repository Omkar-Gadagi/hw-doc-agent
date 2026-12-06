from app.extractors.base import ExtractionResult, InputFile
from app.extractors.table_parsers import parse_table
from app.extractors.tabular import read_tables


def extract_spreadsheet(file: InputFile) -> ExtractionResult:
    res = ExtractionResult()
    try:
        tables = read_tables(file.path)
    except Exception as exc:
        res.warn("unreadable_file", f"Could not read spreadsheet: {exc}", file)
        return res
    for table in tables:
        kind = parse_table(
            file,
            table,
            res,
            # Spec sheets: any row "label | value" is useful; elsewhere only known fields.
            kv_catalog_only=file.kind != "spec_sheet",
        )
        if kind is None and any(any(r) for r in table.rows):
            res.warn(
                "unrecognized_table",
                f"Sheet '{table.name}': no BOM / pin / spec header found",
                file,
                table.locator_prefix,
            )
    return res
