"""Structured qualifiers supplement the verbatim engineering condition text."""

import re

from pydantic import BaseModel


class MeasurementCondition(BaseModel):
    current_type: str | None = None
    operating_mode: str | None = None
    duration: str | None = None
    test_condition: str | None = None
    bound: str | None = None
    raw: str


def parse_conditions(text: str) -> MeasurementCondition:
    current = re.search(r"\b(?:AC\s*RMS|RMS|AC|DC)\b|(?<=V)(?:AC|DC|rms)\b", text, re.I)
    mode = re.search(r"\b(?:continuous|peak|operating|storage|nominal)\b", text, re.I)
    duration = re.search(r"\bfor\s+(\d+(?:\.\d+)?\s*(?:s|sec|seconds?|minutes?|ms))\b", text, re.I)
    condition = re.search(r"(?:@|\bat)\s+([^,;]+)", text, re.I)
    bound = re.search(r"(?:^|\s)([<>]=?)\s*\d", text)
    return MeasurementCondition(
        current_type=current.group(0).upper() if current else None,
        operating_mode=mode.group(0).lower() if mode else None,
        duration=duration.group(1) if duration else None,
        test_condition=condition.group(1) if condition else None,
        bound=bound.group(1) if bound else None,
        raw=text,
    )
