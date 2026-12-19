# Quality metric definitions

Field precision is correct predictions divided by predictions within an explicitly annotated scope. Recall is correct predictions divided by expected values. Report counts, scope and unannotated fields. Undefined denominators must be distinguished from demonstrated accuracy in future evaluation work.

Numeric fidelity measures correct magnitude, units, min/typ/max roles and applicable conditions against reviewed references. Existing score.py currently compares Measure values within its supported schema and tolerance. This does not establish complete condition accuracy.

Provenance accuracy measures whether a field links to the correct file and location. Conflict recall measures detected annotated contradictions divided by all annotated contradictions. False conflict rate measures falsely flagged nonconflicting cases divided by annotated nonconflicting cases. Neither is comprehensively measured by the current single golden benchmark.

Source coverage requires accounting for every input as processed, pending, skipped with reason or failed. Claim accuracy requires independent annotation of generated statements. Review duration requires comparable tasks and reviewers. Processing duration includes wall time and must distinguish cold and warm runs.

Record severity-specific errors and sample counts. Never equate repeatability, mocked AI tests or manual corrections with automatic extraction correctness.
