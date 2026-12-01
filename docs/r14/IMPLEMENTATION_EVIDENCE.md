# Inventory R14 implementation and rollout record

Date: 1 December 2026, Philippines. Repository: `moraledacaryl-dev/inventory-procurement`. Branch: `codex/r14-inventory-count-readiness-20261201`. Inspected remote main and production checkout both: `6f6723da5a4f22986a8e0cee53272f8a88efb03e`.

## Production findings and authorized setup

The running service configuration uses `hiddenoasis_inventory_live`, not a local/training database. Before setup it contained **zero items, categories, units, locations, balances, movements, lots, reservations, count sessions, recipes and POS mappings**, and one active owner account. A Staff identity projection is not an Inventory login. There is one active projected Staff identity, but no personal Counter or manager accounts. No role or actual staff identity was inferred from it.

Public `/api/v1/ready` returned `{"status":"ready","database":"ok"}`. Backend, frontend and worker services were active. Production preflight passed in the actual server environment. The migration was `0025_rejected_delivery_followup`. Health is not operational GO.

With explicit user approval, a private pre-change PostgreSQL custom-format backup was made and its archive directory verified with `pg_restore --list`. Private server path: `/var/backups/hiddenoasis/inventory/r14-review/inventory-before-r14-20261201T110639Z.dump`. SHA-256: `555ec0fe16a518d361d109ae241dc7e43021b39be3a0dcd48619b36c8a1c6eaf`. Snapshot timestamp: `20261201T110821Z`. The sanitized snapshot remains outside this repository; employee identifiers, credentials, payloads and free-text notes were excluded. This archive inspection is not a restore drill.

The owner then authorized setup. Using the existing owner-authenticated API, created only the real **Hidden Oasis** site (`HO-SITE`, type `site`) and standard **G, KG, ML, L, PC** units. No guessed freezer/chiller zones, items, staff identities, recipes, counts, balances or stock documents were created. Follow-up production totals: 1 location, 5 units, 0 items, 0 count sessions, 0 movements, 0 recipes, 0 POS mappings. The site is suitable for an initial physical survey with the actual shelf/room in each note; actual sublocations require physical confirmation.

## Code changes

| Area | Result |
| --- | --- |
| Guided count entry | Base unit, safe metric/configured pack choices, exact decimal pack/loose preview, item/SKU/barcode search, save/resume, explicit zero and saving a cleared entry as uncounted |
| Blind access | Count-only roles cannot opt into a visible count or recover expected quantities through guided summaries/detail or legacy responses, including after posting |
| Review and concurrent edits | Original book/count/variance presentation retained for authorized reviewers; previous-value checks reject stale edits; creator and guided entry contributors cannot approve their own variance |
| Retry | Guided submit/approval retries return the existing pending/posted state; adjustment document and accounting outbox remain single-posted |
| Missing items | Audited, idempotent count observations with name/category/brand-pack/unit/note; unresolved observations block submission in both guided and legacy workflows; mapping forces a physical recount of the canonical total |
| Lots | Actual lot labels, expiry and status visible without expected lot quantities; aggregate lot variances are blocked from desynchronizing stock and lot balances |
| Staff setup | Owner-only personal Counter/manager creation, required actual location scopes, case-insensitive duplicate email prevention, unique password requirements, access revocation; existing auth and RBAC reused |
| Catalogue imports | Preview includes stable IDs and before-values; rejects review IDs, ambiguous normalized duplicates, unsafe base-unit changes, invalid decimal costs, and unknown new-item cost; blank existing cost/minimum preserves the record; apply revalidates and serializes imports |
| Legacy import bypass | Immediate `/imports/items.csv` directs callers to the existing staged validation/preview/apply workflow |
| Culinary drafts | Existing independent draft revision model retained; new circular intermediate definitions and approval of unresolved optional trial ingredients rejected; published recipe consumption and POS mappings unchanged |

Migration `0026_count_exceptions` adds nullable entry attribution and a count-observation table. It changes no stock, recipe, POS or historical transaction data.

## Executed evidence

- Full backend SQLite suite: **363 passed, 6 skipped**. The skipped cases require PostgreSQL. See `evidence/pytest-sqlite.log`.
- Desktop/mobile relevant existing browser regressions: **23 passed, 1 desktop-only applicability skip**. Includes existing guided counts, item configuration, authenticated staged import and rollout feedback. See `evidence/browser-regressions.log`.
- Final desktop/mobile physical count and account-setup scenarios: **2 passed**. Synthetic data only. Retained images demonstrate blind entry and independent review. They are not a live staff pilot.
- Frontend lint: **0 errors, 5 existing warnings**. Typecheck and production build passed. Python compile and dependency consistency passed.
- SQLite migration forward, downgrade of 0026, and re-upgrade passed in a disposable database. Offline forward SQL generation passed. No production migration was run.
- Reconciliation rerun produced byte-identical output. All seven manifest checksums matched; all 342 PDF pages were nonempty, as was every corresponding supplied text page. Source tables retained: 209 curated entries, 1,465 candidate rows, 452 labels, 56 recipe IDs.
- Backend regressions execute exact metric/pack examples (1 kg + 250 g = 1,250 g; 6 configured 250g portions = 1,500 g), invalid density/unit rejection, decimal precision, unknown versus explicit-zero cost, explicit zero/uncounted, no draft-count stock writes, independent approval, location denial, observation retry/resolution, lot variance holds, stale receipts including net-zero movements, draft production/POS rejection, and prepared-patty Junior/Duo consumption without repeated raw deduction.

Local browser evidence uses Playwright 1.55 with the complete installed Chromium 151 executable, selected explicitly through `E2E_CHROMIUM_EXECUTABLE_PATH`. The matching Chromium 140 download was incomplete locally. CI's unchanged browser workflow installs the pinned supported build. Local browser evidence does not replace PostgreSQL or exact-main release certification.

## Source reconciliation scope and exceptions

`review/source-to-canonical-review.csv` preserves every extraction candidate with source page/line, raw text, revision, proposed review grouping, disposition and draft/hold status. Numerical BOM and converted quantity fields remain blank until actual table verification and unit evidence. All curated ingredients and labels have review records. `catalogue-omissions-and-exceptions.csv` surfaces source labels missing from curated aliases, including ingredients such as coconut cream, as well as unresolved intermediate forms. A row disposition is not an approved item mapping.

The empty live catalogue means there are no existing SKU duplicates to merge. **No** candidate was silently converted into a live SKU or on-hand. Actual pack labels/barcodes, physical presence, supplier cost, raw/cooked form, density and edible yields remain unresolved. 413 extracted rows still have unresolved source labels, plus the explicitly flagged stock, intermediate, egg-form and trial reviews. All 56 recipe records remain drafts or HOLD. A02/A20 originals and latest salad reconciliation remain missing. Recipe/BOM preparation is therefore a traceable draft review, not a completed production BOM library.

## Rollout, rollback and remaining gates

**Code deployment: pending. Operational stock posting: HOLD.** The initial site/unit setup is live, but this patch and migration are not claimed deployed by this record. The user must authorize the concrete change before production release. Use the existing native runbook, not Sites or the Docker script on the native server.

1. Review the PR and obtain release authorization.
2. Require CI, Browser Acceptance, Resilience Assurance, Deployment Validation and Native Deployment Validation for the exact requested main SHA. A PR run does not certify the future main commit.
3. Use `Deploy Inventory Native` or the existing authenticated exact-SHA native runbook. Preserve a fresh verified pre-migration backup. Stop on a failed gate. Run production preflight, migrations, service/health/login smoke checks and retain `INVENTORY RELEASE VERIFIED` evidence.
4. Owner supplies actual staff names/emails and privately distributes unique passwords through `/users`; confirms physical sublocations and movement cutoff. One real area/staff pilot must pass before access expands. No invented/shared staff accounts were created.
5. Staff can begin recording physical evidence immediately using `staff-count-sheet.pdf`. After release and account setup, save unknown-item observations independently of recipes. Physical product mapping and owner-approved opening balances follow reconciliation. No live stock posting is authorized by this code task.

Keep current production main SHA and migration 0025 as the pre-release reference. A code rollback must preserve observations and attribution. Do not automatically downgrade the production database or delete count evidence. If rollback requires schema restoration, restore the verified backup first to an isolated database, check ledger equivalence and obtain the required maintenance authorization. The additive 0026 schema can be retained during a code rollback, but the older UI cannot manage its observations: stop count editing until compatibility is restored.

Remaining culinary gates: exact Knorr product/dilution/cost, ingredient product/pack and allergen verification, all unresolved source mappings, measured intermediate yields, POS variant matching, kitchen trials and explicit owner recipe approval. None of these should postpone physical counting.
