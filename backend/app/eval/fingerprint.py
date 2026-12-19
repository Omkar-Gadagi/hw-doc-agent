"""Content identity without credentials or application database access."""

import hashlib
import json
from pathlib import Path


def hash_inputs(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    }


def normalize_profile(value):
    if isinstance(value, dict):
        return {
            k: normalize_profile(v)
            for k, v in value.items()
            if k not in {"created_at", "generated_at", "extracted_at"}
        }
    if isinstance(value, list):
        return [normalize_profile(v) for v in value]
    return value


def fingerprint_run(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
