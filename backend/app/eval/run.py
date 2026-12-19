"""Read-only extraction evaluation; output is written only when --out is supplied."""

import argparse
import json
import platform
import time
import uuid
from dataclasses import replace
from pathlib import Path

from app.eval.datasets import discover_datasets, validate_dataset
from app.eval.fingerprint import fingerprint_run, hash_inputs, normalize_profile
from app.eval.metrics import score_annotations
from app.eval.report import aggregate_results, render_json, render_markdown
from app.eval.score import load_dir
from app.profile.builder import build_profile


def run_dataset(manifest, source, golden, repeats=1):
    hashes, durations = [], []
    for _ in range(repeats):
        inputs = load_dir(source)
        inputs = [
            replace(
                item, file_id=uuid.uuid5(uuid.NAMESPACE_URL, manifest.dataset_id + "/" + item.name)
            )
            for item in inputs
        ]
        start = time.perf_counter()
        profile = build_profile(inputs)
        durations.append(time.perf_counter() - start)
        data = profile.model_dump(mode="json")
        hashes.append(fingerprint_run(normalize_profile(data)))
    metrics = score_annotations(profile, golden) if golden else None
    if metrics:
        metrics["breakdowns"] = {}
        for detail in metrics["field_details"]:
            actual = profile.fields.get(detail["key"])
            extensions = (
                sorted({Path(o.source.file_name).suffix.lower() for o in actual.observations})
                if actual
                else []
            )
            for dimension, values in [
                ("category", [detail["category"]]),
                ("criticality", [detail["criticality"]]),
                ("method", detail["methods"]),
                ("file_type", extensions),
            ]:
                for value in values:
                    bucket = metrics["breakdowns"].setdefault(
                        dimension + ":" + value, {"correct": 0, "total": 0}
                    )
                    if detail["correct"] is not None:
                        bucket["total"] += 1
                        bucket["correct"] += int(detail["correct"])
    return {
        "dataset_id": manifest.dataset_id,
        "annotation_status": manifest.annotation_status,
        "independent_accuracy_verified": manifest.annotation_status == "independently_reviewed",
        "manifest": manifest.model_dump(),
        "input_hashes": hash_inputs(source),
        "profile_hashes": hashes,
        "repeatable": len(set(hashes)) == 1,
        "durations_seconds": durations,
        "stats": data["stats"],
        "source_coverage": data.get("files", []),
        "warnings": data.get("warnings", []),
        "metrics": metrics,
    }


def run_suite(paths, repeats=1):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    datasets = validate_dataset(paths)
    results = []
    for manifest, source, golden in datasets:
        try:
            results.append(run_dataset(manifest, source, golden, repeats))
        except Exception as exc:
            results.append(
                {
                    "dataset_id": manifest.dataset_id,
                    "annotation_status": manifest.annotation_status,
                    "error": str(exc),
                }
            )
    return {
        "schema_version": "1.0",
        "python": platform.python_version(),
        "implementation_hashes": hash_inputs(Path(__file__).parent),
        "datasets": results,
        "grouped_counts": aggregate_results(results),
        "independent_reviewed_count": sum(
            r.get("independent_accuracy_verified", False) for r in results
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3] / "eval")
    parser.add_argument("--suite", choices=["development", "validation", "holdout"])
    parser.add_argument("--dataset")
    parser.add_argument("--category")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    paths = discover_datasets(args.root / "datasets")
    # Validate all manifests before filtering so split leakage cannot hide in a subset.
    datasets = validate_dataset(paths)
    selected = None
    if args.suite:
        selected = json.loads((args.root / "suites" / (args.suite + ".json")).read_text())
    paths = [
        p
        for p, (m, _, _) in zip(paths, datasets, strict=True)
        if (selected is None or m.dataset_id in selected)
        and (not args.dataset or m.dataset_id == args.dataset)
        and (not args.category or m.product_family == args.category)
    ]
    if args.dataset and not paths:
        parser.error("No matching dataset")
    result = run_suite(paths, args.repeats)
    print(render_markdown(result))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "results.json").write_text(render_json(result), encoding="utf-8")
        (args.out / "report.md").write_text(render_markdown(result), encoding="utf-8")
    if any("error" in r for r in result["datasets"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
