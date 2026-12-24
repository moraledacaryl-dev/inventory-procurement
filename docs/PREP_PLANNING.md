# Batch Prep

Open **Kitchen reference** and choose the recipe. From Operations Desk, choose **Batch Prep → Choose a recipe**. Both open the same card. Check its status, version and part first. If it is on hold, open the batch reference for history only. Ask the lead for the current recipe.

1. Start at 1×. Pick a multiplier or enter a batch size. If the recipe gives a serving count, choose **Servings**. Or choose **Ingredient**, select an item, and enter the amount and unit. Use grams or kilograms for weight and milliliters or liters for volume. Previewing saves nothing.
2. Check the amounts. Do one recipe part at a time. Use the flour guide for split dough and leave egg wash as written. If amounts are unclear, check the source and enter actual amounts by hand. Keep the same cooking times.
3. Choose **Record Batch Prep**. With **Keep proportions** on, changing one amount changes all. Turn it off to change only one. Turning it back on restores the preview. Add extras only if used.
4. Copy the label from the packs. Check the time in Manila and the kitchen. Enter the usable portions you packed, even if the estimate differs. Add lot codes or notes if known. Choose **Save actual prep** once. If the reply is lost, retry the same record with the same label.
5. Managers check the label, kitchen, time, amounts and actual count. Ask for a correction on the same record. Owners can save shared amounts. Check these again when the edition changes. Staff see their own reports in allowed locations. Saving prep changes no stock, prices, approvals or sales.

Carbonara starts with the March 25 yolk control (600 mL cream). A 1 L cream batch is 1.667× the baseline, not a different recipe. The source does not establish the actual number of usable servings or the amount of a Parmesan substitute. Check what the kitchen actually used.

This is a planning and observation workflow. Saving does not change stock, cost, recipes' approval status, catalog prices, POS consumption, or expiry rules. Use the separate governed Production workflow for stock movements once inputs, output yield, and release are verified. Reconfirm a saved baseline if the playbook edition changes.

## Release gates

- Prep observations are evidence, never stock, purchasing or sales entries. One unique label per location. The system keeps the kitchen's stated prep time and the server's record time separately.
- Until a recipe is approved and linked to a stock SKU, use the Prep log only. Do not make a dummy receipt, manually deduct sales, or independently count prep records as available stock.
- Before posting a pilot: verify current ingredient SKUs/units, standard pack and measured yield, opening stock and lot/use-by, Kitchen permissions, service SKU and location, and the POS bridge. Production posts ingredients and output once; POS sells the menu SKU and deducts the usable lot once. Waste is a single movement against the remaining lot. A refund does not restore spoiled or served food.
- Freeze a cutover date/time and reconcile unresolved sales before activating a mapping. Retry only a known eligible sale with its original event ID; do not replay a pre-cutover queue into new stock.
- Staging acceptance: receive raw stock once; make 10 good packs; finalize one sale; replay it (no change); write off one other pack; compare ledger to 8 physical packs. Verify a held sale causes no change and a refund does not restock. Example counts are not a recipe yield. Do not run through the live till with dummy transactions.
