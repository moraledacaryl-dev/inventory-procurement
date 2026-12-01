# Start physical inventory now

Recipe trials do not block physical counting. Do not post stock or approve a recipe just to begin counting.

## Owner / supervisor setup

1. Open `https://inventory.hiddenoasis.app/login`. Use your existing personal owner account.
2. Open **Locations** (`/locations`). The real **Hidden Oasis** site (`HO-SITE`) and G, KG, ML, L and PC units have been created. Add only confirmed physical storage areas. For the initial site survey, record the actual shelf/room in every observation; do not also count that quantity under a child location.
3. After this patch is released, open **Count staff** (`/users`). Add each actual person's name, email and a unique password of at least 12 characters. Choose **Counter** and only their count location. Give credentials privately. The owner can independently review. Inventory manager access permits broader stock operations: assign it only to an actual authorized manager.
4. Agree a count cutoff. Stop receipts, issues, transfers, production and POS consumption in the counted location until review finishes. If a movement occurs, preserve the old session, cancel it and start a fresh physical count. Even net-zero movements invalidate the old snapshot.
5. Pilot one real area with one named counter and an independent supervisor. Confirm save, leave, reopen, blank versus zero and observation handling before expanding. No live staff pilot has been performed by this implementation.

## Staff: first survey of the currently empty catalogue

1. Open **Counts** (`/counts`) with your personal Counter account. Start one blind count for the assigned real site/area.
2. Because the live catalogue initially contains no items, use **Missing items and count observations → Report a missing item or unclear count**. Save one observation per actual product/pack and storage area.
3. Enter item name, category, actual brand/pack label, observed unit and a count note. In the note record unopened packs, loose quantity, exact physical shelf/room, printed lot/expiry, and damage/quarantine. Example format only: `Actual shelf: __; sealed packs: __ x printed __; loose: __ g; lot/expiry as printed: __; condition: __`.
4. Save, reopen and check that each observation is present. Count beverages, bar, housekeeping, linen/property supplies and packaging too. The culinary review list is not the complete property catalogue.
5. Tell the supervisor when your area is finished. Do not submit while observations remain unresolved. Do not create pretend zeroes for supplies still expected for the kitchen trials.

The existing production interface cannot save these observations until the patch is released. Until then, use the printable sheet accompanying this guide and retain the original signed sheets for entry after release.

## Staff: count a verified catalogue line

1. Search by name, SKU or existing barcode. Confirm the product and displayed **base unit**.
2. Enter the actual base quantity. Leave blank until counted. Enter **0** only after checking that none is present. Clearing an entry and saving returns it to uncounted.
3. For partial packs, expand **Count packs or another unit**. Use an exact metric conversion or a supervisor-verified existing item pack conversion. Enter unopened quantity and loose base-unit remainder, check the total, then **Use total**. No density or edible-yield conversions are inferred.
4. **Save my counts**, then leave/reopen to verify. Resolve any save conflict by reloading and checking the physical item. Do not overwrite another operator's work from a stale screen.
5. Finish every mapped line and save before **Submit saved count**. Counters cannot see book quantity, cost or variance, including after posting. A supervisor can return selected lines for recount.

## Supervisor: item mapping and posting are separate decisions

- Review every observation against stable item ID, barcode, exact product variant and supplier pack. The reviewed catalogue CSV contains proposals, not stock or production SKUs. `REVIEW-###` is never a SKU.
- Use **Items** and its existing configuration editor for verified categories, base units, barcodes, pack conversions, supplier terms and location policies. Keep actual brands/cuts, raw/cooked forms, cheeses and beef fat ratios separate. Do not equate grams and millilitres without measured density. Count shell eggs as pieces; measure edible recipe yield separately.
- Resolve an observation to the existing verified item ID. This clears that item's quantity so staff recount the complete quantity, including the resolved observation, once. Exclude a non-stock or duplicate observation only with an explicit reason.
- Unknown acquisition cost remains unknown. Blank import costs preserve existing values; new CSV items require an explicitly supplied cost. A zero entered in the item master is not evidence of a verified free item. Complete supplier/yield/cost evidence before valuation or opening posting.
- This database is genuinely uninitialized: before the **first** stock posting, reconcile all sheets, verified items, quantities and actual costs. Use the existing controlled **opening balances** preview/apply workflow once, with explicit owner authorization. Preserve/cancel the discovery count and start a new baseline count after posting. Never also post its quantities as count adjustments or a receipt.
- Once stock history exists, use count adjustments and normal receiving, never an opening reseed. Review expected / counted / variance in the displayed base unit. The creator and every guided entry operator are excluded from approving their own variance.
- Lot variance posting is held: reconcile the actual lot through existing lot transactions, then start a fresh count. Aggregate counts cannot silently change lot balances. Record unexpected lots/expiry and damage as observations; do not invent identifiers or consume quarantined stock.
- Retrying a successful guided approval returns its original document. Check ledger, balance, lot and accounting-outbox identity once. No financial void/refund should restore recipe ingredients.

## Count-start checklist

- [ ] Named staff account and correct location scope; independent reviewer available.
- [ ] Confirmed location/cutoff; stock movements controlled.
- [ ] Scales checked; pack labels and counted units understood.
- [ ] Blank, zero, not present, damaged and pending delivery distinguished.
- [ ] Original sheets / saved observations retained; no unreviewed catalogue import.
- [ ] One-area staff pilot passes save/reopen/recount before broader rollout.
- [ ] Owner separately authorizes any opening/count posting and any future recipe release.
