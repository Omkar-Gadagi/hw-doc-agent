# Baseline issue register

| ID | Finding | Evidence / reproduction | Disposition |
|---|---|---|---|
| P0-001 | Database-backed verification initially unavailable | Resolved after Docker startup and escalated connectivity | Closed, all 247 tests passed on isolated database |
| P0-002 | Python helper reports no installed managed interpreter | backend/py.ps1 discovery fails although Python 3.12.16 exists in uv directory | Direct installed interpreter used, no helper edits |
| P0-003 | Test fixtures reset the selected database | tests/conftest.py _migrated_db downgrades and _clean_tables truncates | Verify a disposable target before future execution |
| P0-004 | Single golden product limits general accuracy claims | eval/golden/rs485-gateway.json | Phase 1 independent annotations |
| P0-005 | Empty metric denominator returns 1.0 | app/eval/score.py _pr | Phase 1 explicit unavailable metrics |
| P0-006 | Review/export runtime initially unverified | Existing Gate 1/Gate 2 and export suite now passes | Closed for existing automated coverage; live AI remains unverified |
| P0-007 | Sample accuracy mostly unannotated | Three other packages lack independent golden files | Phase 1 annotation |

Source-level concerns from the preceding audit, including engineering-warning approval behavior and historical source association, remain hypotheses requiring targeted runtime tests. They are not newly confirmed defects from this execution.
