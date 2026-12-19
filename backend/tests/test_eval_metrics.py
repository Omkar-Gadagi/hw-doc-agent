import copy
import json
from pathlib import Path

import pytest

from app.eval.compare import compare_runs
from app.eval.datasets import validate_dataset
from app.eval.fingerprint import hash_inputs
from app.eval.metrics import precision_recall, score_annotations
from app.eval.run import run_suite
from app.eval.schema import DatasetManifest
from app.eval.score import load_dir
from app.profile.builder import build_profile

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "counts,expected",
    [
        ((0, 0, 0), (None, None)),
        ((0, 0, 10), (None, 0)),
        ((0, 10, 0), (0, None)),
        ((8, 10, 12), (0.8, 8 / 12)),
    ],
)
def test_denominators(counts, expected):
    metric = precision_recall(*counts)
    assert (metric["precision"], metric["recall"]) == expected


def test_annotation_requires_review_evidence():
    with pytest.raises(ValueError):
        DatasetManifest(
            dataset_id="x",
            product_family="x",
            product_group="x",
            difficulty="L1",
            source_directory=".",
            annotation_status="independently_reviewed",
        )


def test_dataset_split_leakage(tmp_path):
    manifest = DatasetManifest(
        dataset_id="x",
        product_family="x",
        product_group="same",
        difficulty="L1",
        source_directory=".",
        annotation_status="pending_review",
    )
    paths = []
    for name, split in [("one", "development"), ("two", "holdout")]:
        path = tmp_path / (name + ".json")
        path.write_text(
            manifest.model_copy(update={"dataset_id": name, "split": split}).model_dump_json()
        )
        paths.append(path)
    with pytest.raises(ValueError, match="cross splits"):
        validate_dataset(paths)


def test_fingerprint_detects_change(tmp_path):
    path = tmp_path / "input.txt"
    path.write_text("one")
    before = hash_inputs(tmp_path)
    path.write_text("two")
    assert hash_inputs(tmp_path) != before


def test_annotations_and_regressions():
    profile = build_profile(load_dir(ROOT / "samples/rs485-gateway"))
    legacy = json.loads((ROOT / "eval/golden/rs485-gateway.json").read_text(encoding="utf-8"))
    assert score_annotations(profile, legacy)["numeric_fidelity"] == 1
    assert score_annotations(profile, legacy)["fields"]["precision"] == 1
    golden = {
        "scored_prefixes": ["power.input_voltage"],
        "fields": {
            "power.input_voltage": {
                "value": {"min": 9, "typ": 24, "max": 36, "unit": "V"},
                "criticality": "critical",
            }
        },
    }
    metric = score_annotations(profile, golden)
    assert metric["numeric_fidelity"] == 1
    assert metric["pins"] is None
    assert metric["provenance"]["accuracy"] is None
    before = {"datasets": [{"dataset_id": "x", "metrics": metric}]}
    changed = copy.deepcopy(before)
    changed["datasets"][0]["metrics"]["fields"]["precision"] = 0.5
    changed["datasets"][0]["metrics"]["field_details"][0]["correct"] = False
    issues = compare_runs(before, changed)
    assert {i["issue"] for i in issues} == {"metric_regression", "critical_field_error"}
    golden["fields"]["power.input_voltage"]["value"]["max"] = 48
    assert score_annotations(profile, golden)["numeric_fidelity"] == 0


def test_pending_dataset_is_not_scored():
    result = run_suite([ROOT / "eval/datasets/env-sensor-hub/manifest.json"], repeats=3)
    row = result["datasets"][0]
    assert row["metrics"] is None
    assert row["repeatable"]
    assert result["independent_reviewed_count"] == 0


def test_provenance_units_missing_and_warning_scope():
    profile = build_profile(load_dir(ROOT / "samples/rs485-gateway"))
    source = profile.fields["power.input_current"].observations[0].source
    golden = {
        "scored_prefixes": ["power.input_current", "imaginary."],
        "fields": {
            "power.input_current": {
                "value": {"typ": 85, "max": 160, "unit": "mA"},
                "expected_sources": [{"file_name": source.file_name, "locator": source.locator}],
            },
            "imaginary.value": {"value": {"text": "missing"}},
        },
    }
    result = score_annotations(profile, golden)
    assert result["numeric_fidelity"] == 1
    assert result["provenance"]["accuracy"] == 1
    assert result["field_details"][1]["missing"]
    assert result["warnings"] is None
    golden["fields"]["power.input_current"]["expected_sources"][0]["locator"] = "wrong"
    assert score_annotations(profile, golden)["provenance"]["accuracy"] == 0
