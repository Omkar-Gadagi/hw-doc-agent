"""Conservative content classification; explicit user selections always win."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ClassificationResult:
    kind: str
    origin: str
    reason: str


def classify_content(path: Path, fallback: str, origin: str = "legacy") -> ClassificationResult:
    if origin in {"manual", "legacy"}:
        return ClassificationResult(
            fallback, origin, "Preserved existing or explicit classification"
        )
    try:
        if path.suffix.lower() in {".xlsx", ".xlsm", ".csv", ".tsv"}:
            from app.extractors.tabular import find_header, read_tables, split_at_headers

            kinds = {
                h.kind
                for t in read_tables(path)
                for p in split_at_headers(t)
                if (h := find_header(p)) is not None
            }
            mapped = {
                "bom": "bom",
                "pins": "pin_mapping",
                "spec": "spec_sheet",
                "requirements": "spec_sheet",
            }
            recognized = {mapped[k] for k in kinds if k in mapped}
            if len(recognized) == 1:
                return ClassificationResult(recognized.pop(), "content", "Recognized table headers")
            if len(recognized) > 1:
                return ClassificationResult(
                    fallback, "filename", "Mixed tables; parsed individually"
                )
        elif path.suffix.lower() in {".docx", ".docm", ".html", ".htm"}:
            from app.extractors.requirements import REQUIREMENT
            from app.extractors.wordhtml import blocks_text, read_blocks

            text = blocks_text(read_blocks(path))
            if len(REQUIREMENT.findall(text)) >= 2:
                return ClassificationResult(
                    "spec_sheet", "content", "Repeated requirement identifiers"
                )
    except Exception:
        # The extractor reports unreadable content; classification must not hide the input.
        return ClassificationResult(fallback, "filename", "Content classification unavailable")
    return ClassificationResult(fallback, "filename", "No unambiguous content signature")
