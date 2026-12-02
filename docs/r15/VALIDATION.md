# R15 validation evidence

Local validation, 2 December 2026, isolated synthetic databases only:

| Check | Observed result |
|---|---|
| Python 3.12 compileall | Passed |
| Full backend SQLite pytest | 381 passed, 7 PostgreSQL-only skipped; one existing Starlette deprecation warning |
| Pinned Python dependency check | Passed |
| Frontend ESLint | 0 errors; 5 existing navigation warnings |
| Frontend TypeScript | Passed |
| Next production build | Passed |
| New R15 desktop/mobile scenarios | 6 passed |
| Complete desktop/mobile Playwright suite | 68 passed, 32 intentionally conditional visual captures skipped |
| Populated synthetic migration | 0026 -> 0027 -> 0026 -> 0027, five Items and two policy test recipes preserved |
| PostgreSQL offline SQL | Forward and rollback generated; execution pending CI |
| Full source reconciliation | 25 files hashed; core CSV/JSON and 413 where-used rows agree |
| Live production preflight | Passed on existing R14 release; not candidate deployment evidence |
| Live health | R14 SHA89650d8, migration0026, API/frontend/worker healthy, no backlog/deadletters |

Seven SQLite skips require real PostgreSQL locking/concurrency. CI must certify the candidate's backend-postgres, backend-sqlite, frontend, browser, resilience/restore and native-runbook checks before owner authorization to release. Exact remote results will be recorded below after the candidate is published.

The local Playwright database included synthetic R15 accounts, products, batch labels and deliberately distant test expiry dates. None is production data. The full suite includes blind counts, pack helpers, scoped authorization, independent review, draft workflows and receiving. R15 tests add full 413-item/200-formula review, raw/prepared zero-vs-unknown observations, labelled actual production and frozen cost evidence on both viewports.

Backend integration cases cover garlic/oil -> paste -> sauce -> pizza immediate component issue; measured conversion and partial yield; atomic wrong-unit/shortage/held-lot rejection; retries; lot/aggregate integrity; co-product cost once; recording-error reversal; hold inheritance; trial/control separation; cyclical dependency rejection; shared-stock planning; unknown allergens; source mappings and draft-only native recipes; all source lines resolved; size and Duo multiplier once; modifier replacement and omitted-key rejection; future mapping revision without historical reposting; owner approval; blank opening quantity/cost rejection; and PostgreSQL concurrent execution.

Private local detailed logs and screenshots are in `artifacts/inventory-r15/` outside the nested repository. A rendered staff guide was visually checked. Production backup contents, staff identities/credentials and actual free-text notes are excluded from Git.
