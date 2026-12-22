# Recipe links on POS tickets

In Inventory, an owner opens **Recipes → … → Link recipes to kitchen tickets**. Select the exact sellable size/SKU, the current playbook service card, its one-order ingredient groups and the steps used to serve. A separate prep card is optional. If present, the ticket shows its full setup and method, batch ingredients and the recorded yield in a collapsed section.

Only explicitly linked variants are eligible. The app does not use display names, infer portions, copy data to POS, publish draft formulas, or switch on stock deductions. A link is a kitchen reference, not approval to post transactions. Changes to the published card appear when a ticket recipe is next opened. Stale updates are rejected if another owner changed the edition or its links. A replacement edition must explicitly carry forward or replace the link list once links exist.

Deploy Inventory's read endpoint before the POS drawer. Verify a real current edition and confirm at least one exact service/size link before announcing rollout to kitchen staff. Keep unreviewed variants unlinked; test with a fixture and do not create a live sale to verify a recipe view.
