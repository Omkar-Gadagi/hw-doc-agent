"""Score extraction against a hand-labelled golden profile.

  .\\py.ps1 -m app.eval.score ..\\samples\\rs485-gateway ..\\eval\\golden\\rs485-gateway.json
      [--out ..\\eval\\results\\rs485-gateway.json] [--profile-out profile.json]

Metrics:
  fields     precision / recall over golden keys (value must match, units normalized)
  numeric    fidelity: share of golden numeric fields whose extracted value is exactly right
  status     conflict / missing detection: expected statuses that were reproduced
  pins       precision / recall on (connector, pin, signal)
  bom        precision / recall on (refs, mpn)
  interfaces precision / recall on (type, connector)
"""

import argparse
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from app.extractors.base import InputFile
from app.profile.builder import build_profile
from app.profile.schema import HardwareProfile, Measure
from app.profile.units import measures_equal
from app.services.file_kinds import detect_kind, is_allowed


def load_dir(folder: Path) -> list[InputFile]:
    files = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or not is_allowed(p.name):
            continue
        data = p.read_bytes()
        files.append(
            InputFile(
                file_id=uuid.uuid5(uuid.NAMESPACE_URL, p.name),
                name=p.name,
                kind=detect_kind(p.name).value,
                sha256=hashlib.sha256(data).hexdigest(),
                path=p,
            )
        )
    return files


def _value_matches(expected: dict[str, Any], actual: Any) -> bool:
    if "text" in expected:
        return isinstance(actual, str) and actual.strip().casefold() == expected["text"].casefold()
    if not isinstance(actual, Measure):
        return False
    exp = Measure(
        min=expected.get("min"),
        typ=expected.get("typ"),
        max=expected.get("max"),
        unit=expected.get("unit"),
    )
    return measures_equal(exp, actual, rel_tol=1e-4)


def _pr(tp: int, n_pred: int, n_gold: int) -> dict[str, float]:
    p = tp / n_pred if n_pred else 1.0
    r = tp / n_gold if n_gold else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "predicted": n_pred,
        "gold": n_gold,
    }


def score(profile: HardwareProfile, golden: dict[str, Any]) -> dict[str, Any]:
    gold_fields: dict[str, dict[str, Any]] = golden["fields"]
    errors: list[str] = []

    # fields: precision over predicted keys that the golden set labels (catalog + component keys)
    labelled_prefixes = tuple(
        golden.get(
            "scored_prefixes",
            [
                "product.",
                "power.",
                "interface.",
                "environmental.",
                "mechanical.",
                "firmware.version",
                "protection.",
                "processor.",
                "compliance.",
                "component.",
            ],
        )
    )
    predicted = {
        k: f
        for k, f in profile.fields.items()
        if k.startswith(labelled_prefixes) and f.value is not None
    }
    tp = 0
    numeric_total = numeric_ok = 0
    for key, exp in gold_fields.items():
        if "value" not in exp:
            continue
        f = profile.fields.get(key)
        ok = f is not None and f.value is not None and _value_matches(exp["value"], f.value)
        if "text" not in exp["value"]:
            numeric_total += 1
            numeric_ok += ok
        if ok:
            tp += 1
        else:
            errors.append(
                f"field {key}: expected {exp['value']}, got {f.display if f else 'nothing'}"
            )
    gold_with_value = sum(1 for e in gold_fields.values() if "value" in e)
    false_pos = [k for k in predicted if k not in gold_fields]
    errors += [f"unexpected field {k} = {predicted[k].display}" for k in false_pos]
    # precision: of the scored fields we produced, how many carry the right value
    fields_metric = _pr(tp, len(predicted), gold_with_value)

    # statuses (conflict / missing)
    status_total = status_ok = 0
    for key, exp in gold_fields.items():
        if "status" in exp:
            status_total += 1
            f = profile.fields.get(key)
            if f is not None and f.status.value == exp["status"]:
                status_ok += 1
            else:
                errors.append(
                    f"status {key}: expected {exp['status']}, got "
                    f"{f.status.value if f else 'absent'}"
                )

    # pins
    gold_pins = {tuple(p) for p in golden.get("pins", [])}
    pred_pins = {(p.connector, p.pin, p.signal) for p in profile.pins}
    errors += [f"missing pin {p}" for p in sorted(gold_pins - pred_pins)]
    errors += [f"unexpected pin {p}" for p in sorted(pred_pins - gold_pins)]

    # bom
    gold_bom = {(tuple(sorted(b["refs"])), b.get("mpn")) for b in golden.get("bom", [])}
    pred_bom = {(tuple(sorted(b.refs)), b.mpn) for b in profile.bom}
    errors += [f"missing BOM line {b}" for b in sorted(gold_bom - pred_bom, key=str)]
    errors += [f"unexpected BOM line {b}" for b in sorted(pred_bom - gold_bom, key=str)]
    gold_dnp = set(golden.get("dnp_refs", []))
    pred_dnp = {r for b in profile.bom if b.dnp for r in b.refs}

    # interfaces
    gold_if = {tuple(i) for i in golden.get("interfaces", [])}
    pred_if = {(i.type, i.connector) for i in profile.interfaces}
    errors += [f"missing interface {i}" for i in sorted(gold_if - pred_if, key=str)]
    errors += [f"unexpected interface {i}" for i in sorted(pred_if - gold_if, key=str)]

    return {
        "fields": fields_metric,
        "numeric_fidelity": round(numeric_ok / numeric_total, 4) if numeric_total else 1.0,
        "numeric": {"correct": numeric_ok, "total": numeric_total},
        "status_detection": {"correct": status_ok, "total": status_total},
        "pins": _pr(len(gold_pins & pred_pins), len(pred_pins), len(gold_pins)),
        "bom": _pr(len(gold_bom & pred_bom), len(pred_bom), len(gold_bom)),
        "dnp": {
            "correct": gold_dnp == pred_dnp,
            "expected": sorted(gold_dnp),
            "got": sorted(pred_dnp),
        },
        "interfaces": _pr(len(gold_if & pred_if), len(pred_if), len(gold_if)),
        "errors": errors,
    }


def format_report(name: str, s: dict[str, Any]) -> str:
    def row(label: str, m: dict[str, Any]) -> str:
        return (
            f"| {label} | {m['precision']:.2f} | {m['recall']:.2f} | {m['f1']:.2f} | "
            f"{m['tp']}/{m['gold']} |"
        )

    lines = [
        f"## Extraction eval: {name}",
        "",
        "| Area | Precision | Recall | F1 | Matched |",
        "|---|---|---|---|---|",
        row("Fields (values)", s["fields"]),
        row("Pins", s["pins"]),
        row("BOM lines", s["bom"]),
        row("Interfaces", s["interfaces"]),
        "",
        f"- Numeric fidelity: **{s['numeric_fidelity']:.0%}** "
        f"({s['numeric']['correct']}/{s['numeric']['total']} numeric fields exactly right)",
        f"- Conflict / missing detection: {s['status_detection']['correct']}/"
        f"{s['status_detection']['total']}",
        f"- DNP parts detected correctly: {'yes' if s['dnp']['correct'] else 'no'}",
    ]
    if s["errors"]:
        lines += ["", "Errors:", *[f"- {e}" for e in s["errors"]]]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sample_dir", type=Path)
    ap.add_argument("golden", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--profile-out", type=Path)
    args = ap.parse_args()

    profile = build_profile(load_dir(args.sample_dir))
    golden = json.loads(args.golden.read_text(encoding="utf-8"))
    result = score(profile, golden)
    print(format_report(args.sample_dir.name, result))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    if args.profile_out:
        args.profile_out.write_text(profile.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
