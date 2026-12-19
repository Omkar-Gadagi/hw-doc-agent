"""Detect score regressions without treating missing evidence as a pass."""

import argparse
import json
from pathlib import Path


def compare_runs(baseline, current):
    old = {r["dataset_id"]: r for r in baseline["datasets"]}
    new = {r["dataset_id"]: r for r in current["datasets"]}
    findings = []
    for name, before in old.items():
        after = new.get(name)
        if after is None or "error" in after:
            findings.append({"dataset_id": name, "issue": "missing_or_failed_dataset"})
            continue
        if before.get("input_hashes") != after.get("input_hashes"):
            findings.append({"dataset_id": name, "issue": "changed_inputs"})
        a_numeric = (before.get("metrics") or {}).get("numeric_fidelity")
        b_numeric = (after.get("metrics") or {}).get("numeric_fidelity")
        if a_numeric is not None and (b_numeric is None or b_numeric < a_numeric):
            findings.append({"dataset_id": name, "issue": "numeric_regression"})
        for area in ("fields", "pins", "bom", "interfaces", "conflicts"):
            a = (before.get("metrics") or {}).get(area) or {}
            b = (after.get("metrics") or {}).get(area) or {}
            for metric in ("precision", "recall"):
                if a.get(metric) is not None and (b.get(metric) is None or b[metric] < a[metric]):
                    findings.append(
                        {
                            "dataset_id": name,
                            "issue": "metric_regression",
                            "area": area,
                            "metric": metric,
                            "before": a[metric],
                            "after": b.get(metric),
                        }
                    )
        for field in (after.get("metrics") or {}).get("field_details", []):
            if field["criticality"] == "critical" and field["correct"] is False:
                findings.append(
                    {"dataset_id": name, "issue": "critical_field_error", "field": field["key"]}
                )
    return findings


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--current", type=Path, required=True)
    args = p.parse_args()
    findings = compare_runs(
        json.loads(args.baseline.read_text(encoding="utf-8")),
        json.loads(args.current.read_text(encoding="utf-8")),
    )
    print(json.dumps(findings, indent=2))
    if findings:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
