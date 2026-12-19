# Phase 1 completion report

The evaluation framework and registry are implemented. Independent real-world accuracy qualification remains open because no independently reviewed product packages were supplied. Phase 2 has not started.

## Implemented work

Added app/eval/schema.py, datasets.py, metrics.py, fingerprint.py, run.py, report.py and compare.py. Existing score.py and its CLI remain unchanged. Added tests/test_eval_metrics.py, four dataset manifests, development/validation/holdout suite files, reference JSON schemas, proposed thresholds and evaluation instructions in eval/README.md.

The runner validates manifest metadata, detects duplicate identifiers and related revisions crossing splits, resolves paths relative to manifests, assigns dataset-scoped file identifiers, hashes input contents and evaluator implementation, records extraction durations and normalized profile hashes, and emits JSON plus Markdown. It supports dataset, product category and suite filtering. Source accounting includes processed, pending, failed and skipped extraction records for accepted inputs. All original source files are hashed, including unsupported extensions.

The scoring wrapper preserves legacy scope behavior and adds explicit unavailable denominators, canonical unit conversion, field-level correct/missing classifications, severity/category/method/file-type counts, exact provenance annotation matching, status-labelled conflict metrics and optional warning-code counts. Scores are only produced where a golden reference exists. Optional unannotated sections return null. The report records extraction measurements, with independent review status separately declared. It does not measure reviewed document output or AI claims.

The comparator detects missing/failed datasets, changed inputs, precision/recall declines, numeric fidelity declines and incorrect critical annotated fields. Proposed thresholds are documented targets and are not enforced as release criteria. Group summaries currently contain count totals by product family, difficulty and annotation status. Source-method/file-type breakdowns may overlap because a field can have multiple supporting observations.

## Dataset annotation status

| Dataset | Status | Accuracy evidence |
|---|---|---|
| rs485-gateway | legacy_reference | Existing golden reference, no independent reviewer evidence |
| env-sensor-hub | pending_review | No golden annotations, unscored |
| env-sensor-hub-correct | pending_review | No golden annotations, unscored |
| company-style-bmu | pending_review | No golden annotations, unscored |

The sensor-hub revisions share one product_group and remain in development. Validation and holdout suites are empty. There are zero independently reviewed products. No fabricated golden annotations or reviewer identities were created. JSON schemas describe reference formats; Pydantic models are the runtime validation authority, including required reviewer/date/golden information for an independently_reviewed manifest.

## Verification

The existing full suite plus the initial nine new cases passed: 256 tests in 99.67 seconds. A later unit-equivalence test exposed canonical-unit assumptions in the legacy evaluator. Initial normalization also incorrectly inferred dimensions for some canonical units, which the benchmark caught. The wrapper now uses the actual field unit to select the applicable dimension and preserves already matching units. All ten new cases and six existing builder tests passed after correction. An explicit legacy-golden scoring assertion was added. JUnit records are eval/results/phase-1/test-results.xml and targeted-results.xml. The full suite predates the final wrapper correction; final targeted tests cover that change and legacy builder compatibility.

All four registered packages were evaluated three times with equivalent normalized results. The legacy RS485 scope still scores 26/26 fields, 16/16 numeric values, 11/11 pins, 13/13 BOM entries and 4/4 interfaces. Other packages remain unscored. Self-comparison returned no regressions. Injected regression tests verify detection of declining precision and incorrect critical fields. Lint checks passed for the added evaluator and tests; formatting was applied only to those paths, with the existing score module remaining byte-identical.

Tests ran only against disposable hwdoc_phase1_20261219_01 and hwdoc_phase1_targeted_20261219 databases. Existing application databases and uploaded files were not targeted. Disposable databases remain available for inspection. No dependency installation, migration changes, extractor modifications or application behavior changes were performed.

## Remaining acceptance evidence

The planned 30-product independently reviewed benchmark cannot be completed using these four repository sample packages. Annotation collection, independent review and holdout population remain open. Provenance, warning recall, false-conflict rates and criticality accuracy are only measurable where corresponding annotations are supplied. No current package has complete independent annotations for those dimensions. Runtime declaration of review metadata is not proof of annotation independence.

The original evaluator intentionally remains compatible, including its older empty-denominator behavior; use app.eval.run for explicit unavailable metrics. Field annotation scope must be complete before treating unexpected fields as errors. Historical source snapshot reproducibility, extraction improvements, document claims and review UX remain outside this phase.

Implementation is delivered with these evidence limitations. Phase 2 requires separate authorization.
