"""Keep requirement identity and document context without inventing applicability."""

import re

REQUIREMENT = re.compile(r"\b(?:HRS|SRS|REQ|FRS|FWR)(?:[-_][A-Z0-9]+)+\b", re.I)
INACTIVE_SECTION = re.compile(
    r"\b(?:revision history|change history|table of contents|proposed|future requirements)\b", re.I
)


def extract_requirement_id(text: str) -> str | None:
    found = REQUIREMENT.search(text)
    return found.group(0) if found else None


def extract_document_revision(text: str) -> str | None:
    found = re.search(r"\bDocument\s+(?:revision|rev\.?|version)\s*[:=]\s*([\w.-]+)", text, re.I)
    return found.group(1) if found else None
