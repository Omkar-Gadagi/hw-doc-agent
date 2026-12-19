"""Resolve manifests independently of process working directory."""

import json
from pathlib import Path

from app.eval.schema import DatasetManifest, GoldenProfile


def discover_datasets(root: Path) -> list[Path]:
    return sorted(root.glob("*/manifest.json"))


def load_dataset(path: Path):
    manifest = DatasetManifest.model_validate_json(path.read_text(encoding="utf-8"))
    source = (path.parent / manifest.source_directory).resolve()
    if not source.is_dir():
        raise ValueError(f"Missing source directory: {source}")
    golden = None
    if manifest.golden:
        golden = json.loads((path.parent / manifest.golden).read_text(encoding="utf-8"))
        GoldenProfile.model_validate(golden)
    if manifest.annotation_status == "pending_review" and golden is not None:
        raise ValueError("Pending annotations cannot provide scored ground truth")
    return manifest, source, golden


def validate_dataset(paths: list[Path]):
    datasets = [load_dataset(p) for p in paths]
    ids: set[str] = set()
    groups: dict[str, str] = {}
    for manifest, _, _ in datasets:
        if manifest.dataset_id in ids:
            raise ValueError(f"Duplicate dataset ID: {manifest.dataset_id}")
        ids.add(manifest.dataset_id)
        if groups.get(manifest.product_group, manifest.split) != manifest.split:
            raise ValueError(f"Related revisions cross splits: {manifest.product_group}")
        groups[manifest.product_group] = manifest.split
    return datasets
