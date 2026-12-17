# Counting packs and containers

Start the count normally. Each verified item shows its stock unit beside the
quantity field. Leave it blank until checked, and enter zero only after checking
that none is there. Items tracked in pieces do not need a scale.

## Sealed and opened packs

Use **Weigh opened packs or containers** on the verified stock item. Choose the
matching setup. When there is none, select **Set up a package** and follow the
steps on that item:

1. Name the exact brand and package size. Copy the net quantity from the
   printed label, including its unit.
2. Weigh one full, unopened package. Enter the scale reading in grams. No need
   to empty a pack. For mL calculations, use both net quantities if printed;
   otherwise use a known or estimated density for that exact product. If
   those measurements are unavailable, keep counting in the regular field or
   document the actual observation for review rather than assuming a density.
3. Save the setup. Enter the number of matching sealed packs and each opened
   pack's gross weight. **Use this total** replaces the worksheet quantity;
   then select **Save my counts**. The displayed estimate is not a second entry.

For example: a synthetic 200 mL product with a 220 g full gross weight and
an estimated density of 1.05 g/mL has an implied 10 g carton tare. An
opened pack weighing 115 g has approximately 100 mL left. Together with five
sealed packs this gives an estimated total of 1,100 mL.

## Stock in a reusable container

For gram- or kilogram-based stock, choose **Set up an empty container**.
Enter the empty weight of a matching container with the same lid setup.
Later, enter only the container-with-contents weight; the app subtracts the
empty weight. If a matching setup is unavailable, weigh a matching empty
container or tare the scale and enter the net weight in the regular field.

Setups are reusable for that item and location and are not prerequisites for
counting. Use a different name for different brands, sizes, or container
styles. Never put the same stock into both the main quantity and the calculator.
The calculator cannot change a stock unit or post an adjustment. Package
measurements and applied conversions are retained in the audit log; regular
count approval still applies. Ingredient discoveries not mapped to a verified
item, and offline counts, use their existing observation workflow.

### Count times and deliveries

- The session's **Created** time is not the time an item was counted.
- An online checklist observation shows its server save time. Entries made offline show both the original time from the device clock and their later sync time.
- Each verified worksheet quantity shows its own save time. A note-only edit does not change that time, and a requested recount clears the current time until the item is counted again. Older worksheet quantities without a recorded time stay unlabelled as to when they were counted.
- Use the item time in Philippine time (PHT) when comparing with the actual receiving entry for a purchase order at that location. Use the receipt time, not the purchase order creation date; a late-entered receipt or inaccurate offline device clock still needs manual reconciliation. No quantities are automatically adjusted based on these times.
