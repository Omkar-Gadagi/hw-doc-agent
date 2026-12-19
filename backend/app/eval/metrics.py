"""Count-based measurements with explicit unavailable denominators."""

from collections import Counter
from copy import deepcopy

from app.eval.score import _value_matches, score
from app.profile.units import CANONICAL, to_canonical


def precision_recall(tp: int, predicted: int, expected: int):
    if not 0 <= tp <= min(predicted, expected):
        raise ValueError("Invalid true-positive counts")
    p = tp / predicted if predicted else None
    r = tp / expected if expected else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
    if p == 0 and r == 0:
        f = 0.0
    return {
        "tp": tp,
        "predicted": predicted,
        "gold": expected,
        "precision": p,
        "recall": r,
        "f1": f,
    }


def score_annotations(profile, golden):
    golden = deepcopy(golden)
    for key, expected in golden["fields"].items():
        value = expected.get("value", {})
        unit = value.get("unit")
        actual = profile.fields.get(key)
        actual_unit = getattr(actual.value, "unit", None) if actual else None
        if unit and actual_unit and unit != actual_unit:
            # Resolve the unit's dimension through the established unit registry.
            from app.profile.units import in_dimension

            dimension = next(
                (d for d, u in CANONICAL.items() if u == actual_unit and in_dimension(unit, d)),
                None,
            )
            for role in ("min", "typ", "max"):
                if value.get(role) is not None:
                    value[role], canonical = to_canonical(value[role], unit, dimension)
                    value["unit"] = canonical
    result = score(profile, golden)
    # Legacy output remains unchanged. The new runner explicitly marks unannotated areas.
    for area in ("fields", "pins", "bom", "interfaces"):
        if area not in golden:
            result[area] = None
        else:
            m = result[area]
            result[area] = precision_recall(m["tp"], m["predicted"], m["gold"])
    n = result["numeric"]
    result["numeric_fidelity"] = n["correct"] / n["total"] if n["total"] else None
    if "dnp_refs" not in golden:
        result["dnp"] = None
    # Rebuild errors within annotated sections only.
    result["errors"] = [
        e
        for e in result["errors"]
        if not any(
            token in e and section not in golden
            for token, section in [
                (" pin ", "pins"),
                ("BOM line", "bom"),
                ("interface ", "interfaces"),
            ]
        )
    ]
    details = []
    for key, expected in golden["fields"].items():
        actual = profile.fields.get(key)
        correct = (
            (
                actual is not None
                and actual.value is not None
                and _value_matches(expected["value"], actual.value)
            )
            if "value" in expected
            else None
        )
        details.append(
            {
                "key": key,
                "correct": correct,
                "missing": actual is None or actual.value is None,
                "category": key.split(".")[0],
                "criticality": expected.get("criticality", "unspecified"),
                "methods": sorted({str(o.source.method) for o in actual.observations})
                if actual
                else [],
            }
        )
    result["field_details"] = details
    provenance = []
    for key, expected in golden["fields"].items():
        actual = profile.fields.get(key)
        for ref in expected.get("expected_sources", []):
            provenance.append(
                bool(
                    actual
                    and any(
                        all(str(getattr(o.source, k, "")) == v for k, v in ref.items())
                        for o in actual.observations
                    )
                )
            )
    result["provenance"] = {
        "correct": sum(provenance),
        "total": len(provenance),
        "accuracy": sum(provenance) / len(provenance) if provenance else None,
    }
    expected_conflicts = {k for k, v in golden["fields"].items() if v.get("status") == "conflict"}
    labelled = {k for k, v in golden["fields"].items() if "status" in v}
    actual_conflicts = {
        k for k in labelled if k in profile.fields and str(profile.fields[k].status) == "conflict"
    }
    result["conflicts"] = precision_recall(
        len(expected_conflicts & actual_conflicts), len(actual_conflicts), len(expected_conflicts)
    )
    result["warning_counts"] = dict(Counter(w.code for w in profile.warnings))
    if "warnings" in golden:
        expected_codes = Counter(golden["warnings"])
        actual_codes = Counter(w.code for w in profile.warnings)
        result["warnings"] = precision_recall(
            sum((expected_codes & actual_codes).values()),
            sum(actual_codes.values()),
            sum(expected_codes.values()),
        )
    else:
        result["warnings"] = None
    return result
