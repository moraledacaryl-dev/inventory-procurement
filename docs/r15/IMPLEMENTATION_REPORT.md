# R15 implementation and reconciliation report

Prepared 2 December 2026 (Asia/Manila). Release candidate; no R15 deployment or production stock posting. This report distinguishes supplied review evidence from verified operational data. The package is a proposed graph, not an approved catalogue or executable BOM.

## Immediate staff counting

All 15 personal Counter accounts are already active on the current R14 production release. Their existing permissions remain unchanged. Distribute each person's credentials privately from the previously authorized private file; do not share an owner account. Staff may begin a blind physical survey now without waiting for recipe testing.

1. Open https://inventory.hiddenoasis.app and sign in with your own account. Open **Counts** and select **HO-SITE / Hidden Oasis**, the only verified location. Start or resume your assigned count.
2. Work one assigned shelf/area at a time. Record its actual name in each observation. Coordinate receipts, transfers and kitchen use during the survey; record movements and times so the reviewer can reconcile the cutoff.
3. The ingredient catalogue currently has no items. Use the missing-item/observation option for each physical product. In the current live release put quantity, actual unit, brand/pack description, shelf, raw/prepared form, current/trial batch, lot and printed expiry in the note. R15 adds separate structured fields for these observations after deployment.
4. Count purchased raw stock and prepared stock separately. Separate current kitchen preparations from trial batches. Count sealed packs and loose remainder in actual units; do not guess spoon weights, densities, raw-equivalent cooked weights or a pack conversion. Leave an unknown quantity uncounted and explain why; write zero only when absence was verified.
5. Save, resume and check that observations persisted, then tell the supervisor the area is ready for review. With an empty catalogue the app deliberately blocks formal count submission; the supervisor must first map observations to verified items and staff must explicitly recount the resulting lines. Counters do not post stock or approve their own counts. Tell the owner about unidentified/unlabelled/expired stock; do not invent a recipe or expiry.

These per-shelf observations are evidence, not independent whole-site opening balances. The owner must consolidate non-overlapping areas, verify physical identities/units, and reconcile movement cutoffs before posting. If real sublocations are created later, scope staff to them explicitly; parent scope does not automatically grant child locations. Never count the same stock in both parent and child. No actual staff pilot or real physical quantities were supplied during this review.

## Verified existing architecture and live state

Inspected SQLAlchemy models, Alembic history, FastAPI permissions and routes, Next.js count/catalogue/production screens, BOM approvals/revisions, aggregate stock ledger, lots, reservations, purchasing/receiving, costing, inventory-owned selling catalogue, POS event ingestion/outbox and the native deployment runbook.

The existing ledger uses immutable StockDocument/StockMovement transactions and location balances with weighted material cost. Recipes already had approval, yield and ingredient lines; batches and lots existed but execution needed stronger integration. Reused these entities rather than creating a second inventory subsystem. Review jobs reuse DataImportJob and audit logs.

Live checks at 00:35 Manila on 2 December found main `89650d87119b5b600439497af88e4a2fec14a3b0`, migration `0026_count_exceptions`, clean tracked checkout, healthy API/frontend/worker and zero integration backlog/deadletters. The sanitized catalogue snapshot has **0 Item records, 0 categories, 5 units, 1 location, 0 balances/movements/lots/reservations, 0 recipes/recipe lines/POS mappings and 0 count sessions/observations**. Additional checks found no suppliers, supplier-item links, production batches or received Inventory POS sale events. Fifteen active Counter accounts and one active owner exist. Identities and secrets are excluded from reports and Git.

A separate inventory-owned menu catalogue exists: **95 products / 119 variants**, with **112 active sellable variants and 7 inactive variants**. These menu UUIDs are not stock Item UUIDs. Their names, SKUs, barcodes, prices and activity were preserved. No menu was published, renamed, repriced, reactivated or retired.

A private PostgreSQL custom-format backup was created and verified with checksum and pg_restore listing before review: `inventory-before-r15-20261201T142637Z.dump`, SHA256 `355595c7502af71687355cd4d6d388ab2f39286b0088a35b7116996c8db4f39a`. It remains in the private server backup directory. No production restore/downgrade was performed. CI's isolated restore drill is a separate release gate.

## Complete package reconciliation

All 25 supplied files were read and hashed, including the source graph, nine CSVs, manifest, previous instructions/extractions, handbook and original controls. The 342-page handbook matches the already reviewed R14 source; its updated 1-32 cards take priority over legacy cards. All five handwritten controls, Carbonara preview and all three Salad PDF pages were inspected visually. Core CSV and JSON data agree after scalar normalization; all 413 where-used declarations agree with the graph.

| Source class | Actual review count |
|---|---:|
| Purchased candidates | 213 |
| Utilities / packaging | 2 / 6 |
| Stockable prepared candidates / on-demand references | 125 / 11 |
| Finished menu recipe IDs | 56 |
| Combined review records | 413 |
| Formula versions / input relationships | 200 / 1,541 |
| Menu configurations / alternative routes / modifier candidates | 63 / 20 / 14 |

There are **0 verified canonical Item UUID mappings and 413 unmatched review records**, because there are no live stock Items to match. There are **0 existing ingredient duplicate matches**, not 213 verified unique SKUs. Two same-name groups span four review records: purchased chicken wings versus the finished wings menu, and prepared mashed potatoes versus its finished menu reference. These are different roles/forms and are not automatic duplicate merges. Candidate aliases/brands/cuts remain physical verification decisions. Explicit `reference_only`, `exclude_candidate`, `held` and `unresolved` dispositions retain source evidence without forcing a new stock Item.

All **200 formulas remain blocked**: 176 DRAFT_TRIAL, 9 CONTROL_REVIEW, 6 HOLD_FORMULA, 4 HOLD_DILUTION, 4 HOLD_ORIGINAL and 1 HOLD_ADDITIVE. Every supplied header says import_allowed=NO and MEASURE_OR_VERIFY yield. Parsing a number does not verify an ingredient, conversion, portion or yield.

There are **279 distinct input rows requiring item-specific conversion/unit review**. Within those, 136 also have quantity/alternative ambiguity and source-review flags. The diagnostic total is 551 issues, not 551 distinct ingredients or rows. Spoons, cups, cloves, pieces, slices, batches, portions and raw-to-cooked equivalents require actual product measurements. Metric dimension conversion is allowed; density and edible yield are never guessed. No potential item-graph cycle was found; runtime version selection is also checked for cycles.

Six components have no verified formula inputs: Korean, soy garlic, honey mustard, garlic butter finish, wing garlic Parmesan and wing salted egg. Their review IDs are listed in `review/missing-preparation-formulas.csv`. Seventeen purchased candidates have no direct BOM use; see `review/unused-purchased-candidates.csv`. Neither set is automatically activated.

Ten formulas repeat an input key and require explicit phase combination or alternative exclusion: SM-CAKE-6-V1, SM-CAKE-8-V1, SM-CAKE-10-V1, SM-SAUSAGE-ROLL-V1, SM-BRAISED-BEEF-V1, SM-SWEET-SOUR-V1, SM-TARTAR-V1, SM-CAESAR-V1, A09-DEFAULT and A37-DEFAULT. No source rows are silently dropped or added together.

### Original kitchen controls and Knorr decision

- Burger control uses 1,200 g beef; fat ratio, spoon weights and actual patty yield remain unverified. Trials remain separate.
- Carbonara control contains four yolks. Its x2 heading and corrected Quickmelt quantity need confirmation. It cannot share prepared stock or a service BOM with the egg-free R14 trial; do not add an extra yolk by default.
- Garlic mayonnaise x8 column is not exact scaling: salt 1/2 tsp to 3 tsp, pepper 1/4 tsp to 1 tsp and garlic two cloves to eight. Preserve both columns pending a weighed control.
- Buffalo uses ambiguous "less than" cup quantities and an unclear x5/x1 annotation. No numeric amount was chosen.
- Calamares uses 2 kg squid plus marinade; drained/raw-equivalent and prepared weights require measurement. Confirm the actual salt product.
- Original salad dressings are separate control versions. Source shelf-life text is not validated microbiological evidence. Shanghai and whole wings remain held. Raw/cooked thigh routes A13/A40/A44, croquette seasoning, fresh/prepared spaghetti and legacy cards still need individual kitchen review.
- Use the actual Knorr commercial concentrate SKU, weighed concentrate and separately measured water/dilution. Four dilution profiles remain HOLD. No assumed cube weight, concentration or seafood-base availability. Whole/skim milk powder are alternative supplier products. Garlic Parmesan seasoning is separate from Parmesan cheese. Retain Bulalo cooking broth and shrimp oil; do not introduce house chicken/beef stock production.

### Existing selling catalogue reconciliation

For 63 proposed configurations: **27 have one review candidate, 4 have ambiguous candidates and 32 have no candidate**. None is a confirmed service mapping. **81 current variants are not represented** by any source candidate, mostly drinks/extras/packaging; obtain actual formulations rather than inventing them. See `review/menu-configuration-review.csv` and `review/live-menu-preservation.csv`.

Fries, grilled liempo, wings and cheesecake have unresolved commercial variants. The five pizzas have actual 9/12-inch Thin Crust SKUs. Junior/Duo selection needs confirmation; Duo multiplies its Junior build exactly once by two. Existing Duo cheese/mushroom products do not establish an absent Junior SKU. Calamares, Bangus and Garlic Butter Shrimp are inactive and stay so. A56 Cheesy Milk Bread has no current SKU; no Corn Muffin product was found. Sikwate Lava Cake must not map to the hot/iced Sikwate drink. Three charged packaging SKUs need one deduction policy to prevent both sale and meal BOM issuing the same container.

Preservation checksum of the 119 observed variant identities/prices: `7628999d5bc1c09321265b365d06d3c5247a6660047ed65b76c54e65f347e5cb`. Suggestions are exported with exact live UUIDs, never treated as stock Item IDs.

## Implemented candidate behavior

- Migration 0027 adds material form/allergen metadata, structured count observations, selected component recipe versions, release/source evidence, co-products, execution evidence, lot movement trace and POS multipliers/modifier routes. Existing approved recipes retain their policy; existing drafts and every new recipe require owner approval. No stock, recipe line, menu price or POS mapping is seeded/changed by migration.
- Searchable material-review workspace stores a digest-deduplicated source preview. It shows unmatched candidates, held formulas, every original input, alternative routes, modifier candidates and menu review. Mapping requires a real UUID, verified physical product and evidence; identity/unit changes make it stale. Draft creation requires every source line resolved or explicitly excluded, measured base quantities/output yield and traceable evidence. It is atomic, retry-safe and always creates a draft; source holds survive revision.
- Purchased/prepared/menu/non-stocked/utility/packaging forms reuse Items. Non-stocked menu/reference defaults avoid creating artificial physical balances. BOM-used base units cannot be silently reinterpreted. Supplier/batch allergen declarations remain unknown until verified; recursive roll-up exposes missing declarations.
- Explicit versioned multi-level BOMs expand non-stocked work-in-progress once and stop physical issuing at stocked components. Production of sauce consumes actual paste; a pizza sale consumes its immediate dough/sauce/toppings without reissuing flour/tomato/garlic. Trial/control outputs cannot pool on one physical stock Item.
- Production snapshots include selected materials, actual quantities, worker/time, labelled manufactured output, verified expiry and wastage. It atomically posts input/output stock and lot movements with weighted material cost, actual good yield, co-product cost allocation and immutable evidence. No unknown cost becomes a fabricated zero; deliberate zero-cost input requires evidence. Unit precision, shortage/reservation, expiry/quarantine, output/cost rounding and lot-to-aggregate reconciliation are enforced. Cost covers inventory materials; utilities, labor and overhead are not invented.
- Co-products share one actual batch cost with explicit measured outputs/allocation evidence; full cost is never charged to every output. Actual/legacy changed-yield execution must use the explicit measured route. Frozen historical execution details survive later cost/recipe changes. Retry returns the same posting; changed actuals conflict. Owner recording-error reversal creates compensating movements once and blocks downstream-consumed output or mixed valuation; it is not a way to undo physical cooking.
- Lot transfer, waste and receipt retries preserve both aggregate and lot ledgers. Aggregate-only issue cannot bypass a lot-backed balance. Semi production requires actual label/manufacture/expiry; no proposed storage duration is automatically applied. Count observations distinguish unknown from verified zero, raw from prepared and current from trial; observation saving never posts stock. Opening CSV validation rejects blank quantity or cost.
- Planning nets existing stock/reservations once across shared dependencies before calculating shortages; it does not create purchases. Where-used, recursive costing and allergen views expose unresolved routes/costs. A target batch is not a purchase forecast without actual sales/replenishment assumptions.
- POS mappings select an approved complete service version and apply size/Duo multiplier once. Explicit modifier combinations replace the full service route, avoiding default-plus-swap duplication. Revision changes future mapping only and audits old/new selection; posted sale evidence is immutable. Existing refunds/voids still do not return ingredients automatically.

### Current POS dependency

The actual deployed POS integration is enabled, with zero Inventory outbox records and zero legacy recipe documents at inspection. Its event builder sends SKU and quantity but **does not send inventory_modifier_keys**. R15 rejects omitted modifier choices for a modifier-aware route; it cannot infer what the customer selected. A coordinated POS sender update, stable modifier keys and tested complete routes are required before enabling modifier-dependent inventory deduction. No POS repository code, integration setting or live deduction was changed. POS source inspected at `1b82156b9baab54be6dddc56f0e733585548a5ae`.

## Validation and release

Local isolated Python 3.12/pinned-dependency SQLite tests, frontend checks, migration rehearsal and desktop/mobile acceptance were run with synthetic data only. Evidence totals and exact release checks are recorded in `VALIDATION.md`. Existing verification script stages were executed individually with the same compile/pytest/lint/typecheck/build commands. PostgreSQL-only concurrency, historical upgrade, backup/restore and browser CI are required gates before release; a local SQLite skip is not PostgreSQL evidence.

Populated synthetic migration rehearsal: 0026 -> 0027 -> 0026 -> 0027 preserved five legacy Items and approved/draft recipe rows; approved policy false and draft policy true. PostgreSQL forward/rollback SQL generated. No production downgrade attempted. Rollback removes new metadata; do not use it after operational data without a separately reviewed recovery plan.

Release sequence: review the exact PR SHA and all required checks; obtain owner change authorization; merge; re-run every required gate on exact main SHA; deploy through the existing native runbook with a new verified pre-deploy backup; verify head/migration/API/frontend/worker/outbox; then run a supervised real staff count pilot. If any gate fails, stop and retain backup/evidence. Schema rollback is not automatic.

## Remaining operational blockers and owner decisions

1. Physical product/pack verification for all unmatched candidates, actual supplier costs, category/allergen/brand/pack and canonical UUIDs. Reference-only/excluded candidates must be decided, not imported blindly.
2. Actual staff survey, non-overlapping verified storage areas, movement cutoff and independent review. No opening stock exists yet. For existing prepared stock use verified opening/count entry with real lot evidence, not invented historical production. Post once, never both opening and the same count adjustment. Lot-backed opening and aggregate count discrepancies need owner-reviewed lot allocation; do not force a generic aggregate adjustment.
3. Per-formula measured conversions/yields, losses, shelf-life policy, source ambiguities, selected current control and trial isolation. All 200 supplied versions remain blocked; no operational recipe release was performed.
4. A designated independent recipe author/reviewer workflow. Existing maker/approver separation is preserved; the only owner cannot approve a recipe they authored. Role assignment was explicitly deferred by the owner; Counter accounts remain counting-focused. Broader request/buyer/receiver roles are not silently assigned.
5. Actual service portions, inactive products, 32 unmatched configurations, four ambiguous families, 81 uncovered variants, optional sides/modifiers and packaging deduction policy. Preserve selling prices until explicitly reviewed.
6. Coordinated POS modifier event contract and operational opening/cutover before new deduction mappings. No dual deduction with another consumption path.
7. Exact candidate CI certification and explicit R15 merge/deployment authorization, followed by real staff acceptance. Software capability does not certify the restaurant's quantities or culinary formulation.

## Review files

`review/review-bundle.json` is the UI upload (source graph plus supplementary reviews). `source/inventory_graph.json` preserves the original core graph unchanged. `review/item-reconciliation.csv`, `formula-readiness.csv`, `formula-input-review.csv`, `menu-variant-review.csv`, `unused-purchased-candidates.csv`, `missing-preparation-formulas.csv`, `menu-configuration-review.csv`, `live-menu-preservation.csv` and the JSON reports preserve all review rows and source hashes. These are review exports, not automatic opening-stock or production import files. No employee credentials, free-text live notes or private backup contents are included.
