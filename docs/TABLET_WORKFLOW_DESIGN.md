# Hidden Oasis tablet workflow design

The Inventory task desk shows the next step for the work selected. It is not a
second stock system: existing forms, location permissions, approvals and the
stock ledger remain authoritative. Choosing or reordering a task never submits
data. The desk reads active counts from the scoped Counts workspace; a failed
lookup does not imply that no counts exist.

## Staff paths

| Task | One entry point | Avoid duplicate entries |
| --- | --- | --- |
| Count | Count stock → continue the actual active session by storage area, or start one only when the list is clear | A count is what is physically present, not a purchase. Blank is not confirmed zero. |
| Kitchen prep | Recipe playbook → open a card → Prep log | A scaled recipe is an estimate, and logging its actual yield does not post stock. |
| Receive with a purchase order | Receive a delivery → Yes, match the PO → select the approved PO | Do not record that delivery again as a direct receipt. |
| Receive without a purchase order | Receive a delivery → No, record a direct receipt | Use only when there is no PO to receive against. |
| Waste | Adjustments & Waste → Waste and spoilage | Verify the item, lot and location; check recent entries after uncertainty. |
| Production | Recipes & Production → existing approved-recipe workflow | This is distinct from a non-posting prep log. |
| Sale | POS → active ticket → explicit payment | Do not log the same sale again as a manual Inventory issue. Production and POS setup is separate from this design. |

## Design rules and references

- Deep navy for context, near-white for working surfaces, and high-contrast teal
  for the next action. The system sans stack stays local and legible offline.
  Use clear text labels for status and tabular digits for quantities; never
  distinguish pending, complete or failed by color alone.
- One role-specific task and next step at a time. Keep owner exceptions and
  analytics available but secondary; details do not compete with stock work. Counter accounts still land on Counts, with a
  direct Recipe playbook link beside the offline route.
- Drag gestures are optional and restricted to Reorder tasks. Earlier
  and Later buttons work by touch and keyboard. Ordering is stored by signed-in
  user on each device, not synced, and does not change permissions or records.
- [Shopify POS smart grid](https://help.shopify.com/en/manual/sell-in-person/getting-started/smart-grid):
  a separate mode to personalize shortcuts.
- [Sortly stock counts](https://help.sortly.com/stock-counts): locate and count
  items in place, with review separate from entry.
- [Loyverse POS tablet layouts](https://help.loyverse.com/help/home-sale-screen-layouts):
  split work areas when width permits, not when portrait space is constrained.
- [MarketMan inventory preview](https://www.marketman.com/platform/restaurant-inventory-management-software):
  organize restaurant counts by actual storage and connect records to recipes.
- [WCAG Dragging Movements](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements):
  always offer a no-drag pointer alternative.

## Follow-through

Validate portrait and landscape placement on a physical iPad with kitchen
staff. Next measure the taps and errors for a mixed opened/unopened item count,
one PO receipt, one no-PO receipt and one batch write-off. Preserve current
posting and retry semantics while refining any confusing form step. Confirmed
stock changes should continue to point to their existing document or source
record rather than require a second entry.
