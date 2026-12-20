"""Structured source coordinates alongside the original locator contract."""

import re


def normalize_locator(locator: str) -> dict:
    result = {}
    for key, value in re.findall(r"(?:^|;)([a-z_]+)=([^;]+)", locator):
        if key in {"page", "row", "table", "paragraph", "line", "block"}:
            try:
                result[key] = int(value)
            except ValueError:
                continue
        else:
            result[key] = value
    return result
