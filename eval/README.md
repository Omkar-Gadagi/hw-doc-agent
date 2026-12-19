# Extraction evaluation

Run from backend with the existing Python environment:

```powershell
python -m app.eval.run --suite development --repeats 3 --out ../eval/results/phase-1
python -m app.eval.run --dataset company-style-bmu
python -m app.eval.run --category environmental_sensor
python -m app.eval.compare --baseline ../eval/results/phase-1/results.json --current ../eval/results/phase-1/results.json
```

The legacy `python -m app.eval.score <source_directory> <golden.json>` command is unchanged. New metrics use null for undefined denominators. Unannotated pins, BOM, interfaces and DNP sections are not scored. Field scope follows the legacy scored_prefixes contract; annotate that scope completely before interpreting unexpected fields as false positives.

Each dataset manifest resolves input and golden paths relative to itself. Source files are referenced in samples without duplication. Dataset-scoped UUIDs distinguish identical filenames across products. All input files are hashed, including files outside the upload whitelist. Source coverage records extraction outcomes for accepted inputs. No application database or model endpoint is used by this runner.

Annotation states are pending_review, legacy_reference and independently_reviewed. Independent review requires a reviewer identifier, review date and golden reference. Those declarations still require human verification. RS485 is a legacy reference with no independently verified reviewer record. The other three packages require independent annotation. No golden files were generated from extractor output. Validation and holdout suites are empty. The two sensor-hub revisions share a product_group and must stay in the same split.

Golden references preserve legacy fields, pins, bom, interfaces, dnp_refs and scored_prefixes. Optional field criticality supports critical error reporting. Optional expected_sources use exact Provenance property names such as file_name and locator. Requirement IDs and structured conditions are not yet available in the current extraction schema. Optional warnings is a complete list of expected warning codes, with repetitions representing multiple expected findings. Omitted sections remain unmeasured.

Independent annotation procedure:

1. Inspect original documents without using extracted output as ground truth.
2. Record values, units, conditions, locators, applicability and conflicts.
3. Have another engineer review annotations and resolve disagreements.
4. Mark reviewed scopes and record reviewer/date in the manifest.
5. Keep related revisions in one split and reserve unseen product groups for holdout.

The runner reports extraction quality only. Reviewed-output accuracy, generated claims and human review duration are unavailable until those workflows have independently annotated measurements. Proposed thresholds are goals, not established accuracy. Empty suites provide no acceptance evidence.
