# Scale and record kitchen prep

Inventory → Recipes → Playbook → open a recipe → **Scale & record a prep batch**.

1. Pick the ingredient you already have and enter its amount. Use g/kg or mL/L if shown; weight is never converted to volume. Scale one prep component at a time, not the whole menu plate.
2. Read the scaled quantities and the estimated servings. The estimate uses the serving yield for the base batch. Leave that blank if nobody has measured or estimated it. Owners can save or edit a shared baseline. Staff can use a temporary serving assumption without changing the baseline.
3. Pick **Log from scaled plan**, adjust everything to what you actually used, enter the physical batch label, where and when you prepped, and usable portions packed. The location and label identify the batch across devices and staff. Record a physical batch once; reopen its existing record rather than changing the label. **Log actual prep manually** works without a baseline. Save online.
4. The owner can open the same card to see who recorded the batch and the Manila timestamp. Counters see their own observations at authorized locations. The last 50 records are shown per recipe.

Carbonara starts with the March 25 yolk control (600 mL cream). A 1 L cream batch is 1.667× the baseline, not a different recipe. The source does not establish the actual number of usable servings or the amount of a Parmesan substitute. Check what the kitchen actually used.

This is a planning and observation workflow. Saving does not change stock, cost, recipes' approval status, catalog prices, POS consumption, or expiry rules. Use the separate governed Production workflow for stock movements once inputs, output yield, and release are verified. Reconfirm a saved baseline if the playbook edition changes.

## Release gates

- Prep observations are evidence, never stock, purchasing or sales entries. One unique label per location. The system keeps the kitchen's stated prep time and the server's record time separately.
- Until a recipe is approved and linked to a stock SKU, use the Prep log only. Do not make a dummy receipt, manually deduct sales, or independently count prep records as available stock.
- Before posting a pilot: verify current ingredient SKUs/units, standard pack and measured yield, opening stock and lot/use-by, Kitchen permissions, service SKU and location, and the POS bridge. Production posts ingredients and output once; POS sells the menu SKU and deducts the usable lot once. Waste is a single movement against the remaining lot. A refund does not restore spoiled or served food.
- Freeze a cutover date/time and reconcile unresolved sales before activating a mapping. Retry only a known eligible sale with its original event ID; do not replay a pre-cutover queue into new stock.
- Staging acceptance: receive raw stock once; make 10 good packs; finalize one sale; replay it (no change); write off one other pack; compare ledger to 8 physical packs. Verify a held sale causes no change and a refund does not restock. Example counts are not a recipe yield. Do not run through the live till with dummy transactions.
