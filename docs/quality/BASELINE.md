# Phase 0 baseline

Measured on 19 December 2026 against HEAD f7e6598589df6c5907cc68658a92621bd437e19d and the existing dirty working tree. Scope was Phase 0 only. Application implementation, dependency versions, golden expectations and application data were preserved.

## Results

| Check | Result |
|---|---|
| Ruff lint | Passed, cache disabled |
| Ruff formatting | Passed, 116 files already formatted |
| Pytest collection | 247 tests collected |
| Pytest execution | Passed, 247 tests in 64.84 seconds |
| Migration execution and ORM comparison | Passed through session migration fixture and test_models_match_migrations |
| Frontend type check | Passed |
| Frontend Vite build | Passed, 162 modules transformed |
| RS485 golden benchmark | All scored metrics 100%, no reported errors |
| Deterministic repetition | All four sample packages equivalent over three runs |
| Live AI quality | Unverified, no model requests made |
| Review and export runtime behavior | Existing API, Gate 1, Gate 2, regeneration and export tests passed; AI responses mocked |

Frontend build output was isolated in C:/Users/Omkar/.codex/visualizations/2026/12/19/01a28e7c-72ca-7f33-9d36-a445e3732dcd/phase0-build. Existing frontend/dist was preserved. Node v24.13.1 and npm 11.8.0 were used. Python and backend dependency versions are recorded in the manifest.

The repository Python helper failed to discover an existing uv-managed interpreter. Measurements used the installed Python 3.12.16 executable directly with the existing .pydeps. No installation or upgrade was performed.

## Extraction characterization

| Package | Fields | Pins | BOM lines | Interfaces |
|---|---:|---:|---:|---:|
| RS485 gateway | 39 | 11 | 13 | 4 |
| Environmental sensor hub | 39 | 16 | 19 | 5 |
| Corrected sensor hub | 50 | 16 | 20 | 5 |
| Company-style BMU | 35 | 9 | 6 | 2 |

Counts describe extracted objects, without asserting their correctness. Only RS485 has scored golden expectations. Its scoring scope contains 26 fields, 16 numeric values, 11 pins, 13 BOM entries, four interfaces and one status case. The recorded previous benchmark and fresh score agree.

Machine-readable profiles preserve source accounting and warnings for each package. These require engineering review before broader accuracy claims. No image-model analysis was performed.

## Reproducibility and preservation

eval/baselines/phase-0/manifest.json records tracked and nonignored untracked file hashes, excluding .env and the new baseline directory. It includes lockfile hashes and Git HEAD. Existing ignored runtime uploads were deliberately excluded from the fingerprint and never opened for mutation. There is no claim that ignored application data was independently hash-verified.

measure.py is a measurement utility added within the baseline artifacts. It reads existing source datasets and writes only baseline JSON. Three sequential runs compare JSON after removing generated timestamp keys. Repeatability does not establish correctness.

An initial measurement accidentally decoded UTF-8 golden text with the Windows default encoding, producing a false dimensions mismatch. The baseline utility was corrected to explicitly read UTF-8 and all measurements were rerun. The application and golden file were unchanged.

## Completion state

Phase 0 is complete within the approved checklist. After Docker was started, the full existing suite passed against a newly created disposable database, hwdoc_phase0_20261219_02. The session fixture created that database, applied migrations and truncated only its test tables. The model/migration consistency test passed. JUnit evidence is stored in eval/baselines/phase-0/test-results.xml.

Docker access and database connectivity required execution outside the sandbox. The initial sandboxed pytest attempt targeted a separate newly created database, hwdoc_phase0_20261219_01, stalled without an observed database connection, and was interrupted. It did not produce a test result. The successful retry used the second isolated database to avoid overlapping test targets.

Existing hwdoc and hwdoc_test databases were identified before execution and were never selected as test targets. No application container was restarted. Both disposable databases are retained for inspection, including the empty first-attempt database. No database was deleted. No application source, test fixture, dependency or golden expectation was changed. Final verification found zero changes to fingerprinted original files. Application data preservation follows from target isolation; no independent before/after database content hash is claimed.

The complete suite covers API operations, job handling, profile decisions and carry-forward, Gate 1 approval, document generation with mocked model responses, Gate 2 edits/regeneration/approval and supported export formats. This establishes the existing automated baseline, without asserting live-model quality or manual browser usability. There were zero failed, skipped or errored tests in the successful run.

Phase 1 has not started. Its first input will be this measured baseline, followed by evaluation schema and independent ground truth work after authorization.
