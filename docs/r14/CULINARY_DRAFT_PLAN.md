# R14 culinary preparation: drafts only

Source authority: owner's 1 December 2026 decision, then PDF pages 1–32, then the preserved R12/R13 controls. All 342 extracted pages and every supplied CSV row have been indexed. Raw extraction is not verified numerical BOM data. Full-size visual checks of relevant tables remain necessary before a recipe can be published. No production catalogue item, recipe, POS mapping, price, menu retirement or stock posting was created by the reconciliation script.

## Knorr decision

Use a separately identified, actual **Knorr chicken**, **beef**, **pork**, or suitable **seafood/fish** stock product where applicable. These are product-selection review slots, not confirmed purchased SKUs. Confirm label, allergens, concentration, pack weight, actual price and weighed grams. The source's liquid stock grams must never become the same number of concentrate grams.

Two supported draft structures:

1. Direct dish BOM: measured concentrate **g** plus measured water in its defined unit. Weigh or measure each independently; never use a universal 1 g = 1 ml assumption.
2. Actual prepared dilution: concentrate SKU + water form a measured-yield production-output SKU. A service dish consumes the actual dilution once. Do not also include the same concentrate in the dish BOM. Only create a stocked dilution output if it is actually prepared and held.

Label dilution is a starting trial condition, not a universal concentration. No assumption of one cube per litre, cube weight, pack size, cost or opening quantity is permitted. Seafood-base availability remains unresolved; chicken is not an automatic seafood substitute. Replace Day-1 house-stock preparation tasks, while preserving historical stock recipes and SKUs. Keep Bulalo shank/cooking liquid, braising liquids and shrimp oil where used. Allocated bones/trim must not be costed twice.

## Existing capabilities and preparation plan

The app already has immutable draft revisions (`/recipes/{id}/revise`) with separate IDs, approved-only production and POS mappings. Prepared outputs can be ingredient SKUs for subsequent recipes. Use explicit production of intermediates followed by service consumption; do not recursively deduct their raw inputs again. The patch rejects new circular dependencies and approval of unresolved optional-trial rows. Existing approved recipe consumption is unchanged.

Create separate draft revisions only after mapping actual input/output items and units. The review artifacts intentionally leave unverified quantities, conversions, yields, costs and canonical IDs blank. The code does not ingest the 1,465 extraction candidates as BOM quantities.

| Draft production group | Source / controls | Remaining evidence |
| --- | --- | --- |
| Roasted garlic paste; caramelized onion; boneless chicken | p11 and preserved dish cards | Actual cut/product, measured cooked/drained yield, batch lot |
| Patty mix; cooked patty units; pizza meatballs | p12–14, p20 | Raw mix versus cooked output, saleable 75g-unit yield, fat ratio and actual Duo mapping |
| Tangzhong milk bread; baked buns/loaf/rolls; bun spread | p27–29 | 55g raw bun dough, 10g cheese are draft inputs; weigh baked yield and portions |
| Pizza dough; red/white sauce; cheese blends; garlic butter | p17–20, original pp337–340 | Five flavors, separate 9/12-inch BOMs, provisional 150/260g dough; no modifier leakage |
| Pasta prep and A37–A41 sauces / proteins | p6–10 | Raw/cooked spaghetti yield, Knorr substitution, portioned sauce and seafood product form |
| Rice, garlic seasoning, garlic rice | p25 | Dry-rice and cooked-rice stock forms; measured yield, one consumption path |
| Pickles; dressings; garlic mayo / burger sauces | p13–16; A34–A36 pp264–280 | Latest salad source, drained yield, processed-seasoning allergens |
| Cheesecake base and individual toppings | p21–22 | Actual slice yield, separate topping variants and costs |
| Brownie and fudge sauce | p23 | Bake loss, cut yield and packaging |
| Sikwate R03 cake; separate ganache; frozen baked output | p24 | Raw cake75g + ganache25g are trial inputs; actual baked/frozen output and serving yield |
| Croquettes, nacho topping, fried-chicken sauces and retained dish intermediates | preserved A01–A36 cards | Latest source, actual batches, raw/prepared inventory separation |
| Mashed potatoes and cheesy milk bread A56 | p26, p29, original pp341–342 | R02 yield and product validation; retain historical corn-muffin records |

All 56 recipe IDs have a record in `review/recipe-draft-register.csv`. A13 is Chicken & Waffles. A19 is Signature Fried Chicken. A02 and A20 remain HOLD for missing original current kitchen formulations. Proposed burger prices, pizza prices and all other draft prices do not change published prices. A34–A36 need source reconciliation. No vegetarian assertion is valid for a sauce containing oyster, fish or chicken ingredients; verify all processed labels and cross-contact controls.

## Seven-day work sequence

- Day 1: staff count / physical discovery in parallel with the owner's additive-free kitchen prep. Use shared bread, dough, garlic/onion, dessert and sauce trials. No house-stock batch tasks.
- Days 2–4: record exact products, weighed inputs, net drained/cooked outputs, saleable portions, wastage, packaging and supplier cost. Use one chosen trial candidate and a separate controlled source version.
- Days 5–7: receive specialty ingredients through normal receiving only when actually delivered. Count what arrives. Trial tiny priority batches rather than every possible formula. No duplicate test purchasing.
- Day 7: reconcile count evidence and source mappings; owner approves only kitchen-tested formulations. The 14–30-day quality observations remain future work.

Approval prerequisites remain actual product/unit mapping, measured yield, complete supplier cost, source verification, allergen review, repeatability and explicit owner kitchen-test approval. Inventory counting proceeds while these remain open.
