# Phase 2 implementation and verification report

Scope is extraction accuracy, source understanding and provenance. Phase 3 has not started. The starting main commit was c727e760c3216334144c3296b5fd0a0fdfce1cae and the working tree was clean.

## Delivered changes

| Work package | Implementation |
|---|---|
| Content classification | extractors/classification.py recognizes unambiguous BOM, pin, specification and requirements content. Mixed workbooks retain per-table parsing. Uploads persist filename/content/manual classification origin. Existing records migrate to legacy origin and preserve their classifications. |
| Spreadsheet extraction | extractors/table_layout.py handles vertically merged short header labels without propagating engineering values, reports formulas without cached values and included hidden worksheets. Existing split-header, multi-table, BOM and pin parsing is retained. |
| Word and HTML evidence | extract_document processes individual blocks with section context, paragraph/block locators, requirement identifiers and explicitly labelled document revision. Revision history, contents and future/proposed requirement sections are excluded when heading structure identifies them. Tables retain their section and document context. |
| Engineering sentences | A bounded product-level 'unit/device/product/controller shall operate from' voltage pattern supplements existing named-parameter patterns. It remains a sentence-derived suggestion requiring existing review. |
| PDF and vision | classify_pdf_pages accounts for native, scanned, mixed and blank pages. Vision selects candidate pages rather than only the first document pages. Mixed-PDF transcripts augment native extraction. Remaining unprocessed pages remain pending. Exact unique source-text matches can retain PDF bounding coordinates. |
| Measurements | Nominal percentage tolerance such as 24 VDC ±10% expands to 21.6/24/26.4 V. Structured qualifiers retain current type, operating mode, duration, measurement conditions and inequality symbols alongside raw text. Ambiguous continuous/peak ratings and discrete alternatives remain text rather than guessed ranges. |
| Source attribution | Schema 1.4 adds optional structured coordinates, sections, requirement IDs, document revisions, classification reason/origin and PDF page accounting. Original spreadsheet locator strings remain stable; cell ranges are separate coordinates. Version 1.3 profiles remain readable. Missing/unreadable inputs are explicitly accounted for. |

Primary changed files include app/profile/builder.py, schema.py, reading.py, conditions.py and provenance.py; app/extractors/base.py, classification.py, table_layout.py, tabular.py, table_parsers.py, spreadsheet.py, requirements.py, wordhtml.py, sentences.py, pdf.py and pdf_layout.py; app/jobs/handlers.py; app/vision/reader.py and schema.py; file and vision API modules; core/config.py; models/file.py; schemas/api.py; frontend/src/lib/types.ts and .env.example.

## Configuration and migration

New settings are VLM_MAX_PAGES (default 6), PDF_MIN_TEXT_CHARS (40) and PDF_MAX_PAGES (200). Vision cache reuse now checks processing configuration, model, prompt and content identity. The API reports current analysis consistently with that contract.

Migration 0007_file_classification adds project_files.classification_origin with legacy as the database default. Existing user classifications are preserved. New uploads explicitly set their detected origin, and file-type edits set manual. Migration verification runs only in the disposable test environment. The migration has not been applied to an existing application database. Apply the supplied Alembic migration before running the updated application against that database.

## Accuracy evidence

The final suite evaluation is stored in eval/results/phase-2/results.json and report.md. All four packages were extracted three times. Normalized outputs matched within each package. Comparison with eval/results/phase-1/results.json reports no regressions and no changed source inputs.

| Dataset | Field count before/after | Pins | BOM lines | Independent annotation |
|---|---|---|---|---|
| RS485 gateway | 39 / 39 | 11 | 13 | Legacy reference only |
| Environmental sensor hub | 39 / 39 | 16 | 19 | Pending |
| Corrected sensor hub | 50 / 50 | 16 | 20 | Pending |
| Company-style BMU | 35 / 35 | 9 | 6 | Pending |

The scored RS485 scope remains 26/26 field values, 16/16 numeric values, 11/11 pins, 13/13 BOM entries and 4/4 interfaces. Status detection remains 1/1. These figures do not establish improved real-world accuracy. The three pending packages remain unscored. Independent precision, recall, source-attribution accuracy and 99.5% numeric-fidelity targets cannot be established from the available sample set.

New tests use explicitly specified synthetic inputs rather than extractor-generated golden annotations. They cover content signatures and manual/legacy overrides; missing formula caches and hidden worksheets; merged headers and original row coordinates; requirement evidence and inactive histories; percentage tolerances and numeric roles; ambiguity and standards; mixed/scanned PDF page selection and limits; transcript merging; missing and corrupt files; schema compatibility; and API classification edits.

## Verification

The full regression suite passed with 277 tests in 85.47 seconds, recorded in eval/results/phase-2/test-results.xml. A final measurement metadata consistency fix updates context after manual edits and source selection. The subsequent targeted run passed all 42 extraction, review, Gate 1 API and migration tests in 14.99 seconds, recorded in final-targeted-results.xml. The full suite predates that final context fix. Backend lint, formatting, frontend type checking and isolated production build passed. An initial full run found expected-contract differences for the new schema and tolerance interpretation, a missing sentence extraction case and an incomplete synthetic legacy fixture. Those were corrected. A subsequent run exposed the spreadsheet locator compatibility issue, which was fixed by retaining original locators and adding structured cell ranges.

Existing test expectations changed only for schema 1.4 and the explicitly calculated percentage tolerance range. Existing golden datasets and Phase 1 results remain unchanged.

## Preservation and test environment

Application databases, uploaded storage, .env, dependencies and original sample files were not modified. Docker was running but the application database container was stopped. Tests used a separate container named hwdoc-phase2-tests-20261220 with a fresh database on 127.0.0.1:55432 and no application volume mounts. Initial localhost connection attempts were interrupted before test execution because of connection stalls. Explicit IPv4 was used for successful runs. The application container was not started or restarted.

The frontend build was written outside frontend/dist into the authorized visualization workspace. The isolated test container was stopped after verification and retained for inspection. No Git commit or push is included in this phase.

## Limits and remaining acceptance evidence

This delivers the implemented extraction improvements and automated verification. The independently annotated real-world acceptance gate remains open. There are zero independently reviewed datasets in the registry.

Layout handling is bounded. Word previews use document blocks rather than Word page-layout coordinates. PDF bounding regions are recorded only for unique exact text matches. Complex scanned tables are still transcribed as labelled fields, without reconstruction of complete scanned BOMs or pin tables. Embedded Word/Excel diagrams continue to produce explicit unread-picture warnings. General product-variant applicability, semantic revision supersession, overlapping tables, difficult multi-column layouts and low-quality scans still require engineering review. Content classification confidence is expressed through its reason, without a calibrated probability.

The PDF heuristic treats images with little native text as pending vision input. A page containing substantial text and a large image can still need manual inspection even if it is considered parsed. Page processing limits account for unprocessed pages, but live vision quality has not been measured. Rule severity, new engineering approval policy and contextual conflict resolution are deliberately left for Phase 3.

These limitations must remain visible in assessing Phase 2 completion. The code and controlled tests are delivered; broad real-world accuracy qualification is not claimed.
