# Counting packs and containers

Start the count normally. Each verified item shows its stock unit beside the
quantity field. Leave it blank until checked, and enter zero only after checking
that none is there. Items tracked in pieces do not need a scale.

## Sealed and opened packs

For liquid measured in mL or L, enter the amount you measured in the main
count field. Or select **Count sealed liquid packs**:

1. Enter the number of sealed packs and the mL printed on one pack.
2. Enter the measured mL left in the opened packs.
3. Select **Use liquid total**, then **Save my counts**.

If you weigh opened packs, choose **Weigh opened packs or containers** and
select the saved setup for the same brand and size. If there is no setup,
select **Set up a package**:

1. Enter the exact brand and size and copy the net amount and unit on the label.
2. Weigh one matching full unopened pack. If both mL and grams are printed,
   copy both. Otherwise weigh an empty pack of the same brand and size.
3. Save the setup. Enter the number of sealed packs and the actual scale
   reading for each opened pack. Select **Use this total**, then
   **Save my counts**.

For example, five sealed 200 mL cartons and 100 mL measured from an opened
carton total 1,100 mL. For a matching carton setup, 220 g full and 10 g
empty with 200 mL printed on the label lets the app work out that an
opened carton weighing 115 g holds approximately 100 mL.

If you cannot measure mL and do not have a matching verified setup, report
the actual grams for supervisor review. Leave the unknown count blank;
never guess or enter zero just because it is unknown.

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

### Supervisor setup only

Only a user with count approval permission can enter and explicitly confirm a verified product density when needed. Older manually entered values remain unverified until a supervisor confirms the exact value for the same item and location. Do not use guessed values. Unresolved observations must be reviewed and recounted before stock can be posted.

### Count times and deliveries

- The session's **Created** time is not the time an item was counted.
- An online checklist observation shows its server save time. Entries made offline show both the original time from the device clock and their later sync time.
- Each verified worksheet quantity shows its own save time. A note-only edit does not change that time, and a requested recount clears the current time until the item is counted again. Older worksheet quantities without a recorded time stay unlabelled as to when they were counted.
- Use the item time in Philippine time (PHT) when comparing with the actual receiving entry for a purchase order at that location. Use the receipt time, not the purchase order creation date; a late-entered receipt or inaccurate offline device clock still needs manual reconciliation. No quantities are automatically adjusted based on these times.
