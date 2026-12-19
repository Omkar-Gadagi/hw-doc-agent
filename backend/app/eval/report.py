"""Human-readable summary preserving annotation limitations."""

import json


def aggregate_results(rows):
    groups = {}
    for row in rows:
        if not row.get("metrics"):
            continue
        manifest = row["manifest"]
        for dimension in ("product_family", "difficulty", "annotation_status"):
            value = manifest[dimension]
            key = dimension + ":" + value
            group = groups.setdefault(key, {"products": 0, "tp": 0, "predicted": 0, "gold": 0})
            group["products"] += 1
            for count in ("tp", "predicted", "gold"):
                group[count] += (row["metrics"].get("fields") or {}).get(count, 0)
    return groups


def render_json(result):
    return json.dumps(result, indent=2, ensure_ascii=False)


def render_markdown(result):
    lines = [
        "# Extraction evaluation",
        "",
        "Accuracy applies only to annotated scopes.",
        "",
        "| Dataset | Annotation | Field precision | Numeric fidelity | Repeatable |",
        "|---|---|---|---|---|",
    ]
    for row in result["datasets"]:
        metrics = row.get("metrics") or {}
        fields = metrics.get("fields") or {}

        def show(v):
            return f"{v:.2%}" if v is not None else "Unavailable"

        lines.append(
            f"| {row['dataset_id']} | {row['annotation_status']} | "
            f"{show(fields.get('precision'))} | {show(metrics.get('numeric_fidelity'))} | "
            f"{row.get('repeatable', False)} |"
        )
    lines += [
        "",
        "Independent accuracy is unverified unless explicitly reviewed.",
        "Empty validation/holdout suites contain no acceptance evidence.",
    ]
    return "\n".join(lines) + "\n"
