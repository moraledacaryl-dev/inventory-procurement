# Offline physical observations

Staff can record ingredient observations without internet after preparing their device online. This complements the existing stock worksheet: observations require supervisor reconciliation and do not post stock.

## Staff steps

1. On WiFi, sign in with your own Inventory account. Start or continue an open count for the actual storage area.
2. Choose **Prepare offline counting**, select that count, and tap **Prepare offline copy**. Wait for the ready confirmation on the device you will carry.
3. Keep **Offline counting** open. Search the ingredient or preparation, or choose **Record an unlisted item**. Enter the physical quantity, actual unit, shelf, brand/pack and any batch, lot or expiry printed on the container. Weights and piece counts may both be recorded. Do not guess a conversion.
4. Tap **Save on this device** for each observation. Check the waiting-to-sync number. Blank quantity means unknown; enter zero only after physically checking.
5. Back on WiFi, use the same browser, device and staff account. Tap **Check connection** if shown, then **Sync saved counts**. Wait until every observation says **Saved online** and the waiting number is zero.
6. Open the online count and hand observations to the supervisor for review. Reconciliation and stock posting keep the existing permissions and approval steps.

Keep different batches, units and brands in separate entries; avoid counting the same physical stock twice. Form drafts recover after reload once **Form saved on this device** appears. A form draft is not yet a saved observation: finish with **Save on this device**.

Do not clear browser data, use a temporary/private browsing session or change devices before syncing. Browser storage can be removed by the device or user; a device copy is not a server backup. **Download a backup copy** exports saved observations for emergency supervisor reference; this release does not import that file automatically. A failed storage write keeps the form and does not claim success. If preparation or storage fails, remain connected or use a paper count.

## Scope and safeguards

- The prepared catalogue contains the existing 344 review names (213 purchased candidates, 125 stocked preparations, 6 packaging candidates). Review keys are source references, not item IDs. On-demand components are not invented as stocked items.
- No opening balances, unit factors, supplier costs, recipes, menu mappings or POS deductions are created or activated by offline preparation or sync.
- The API requires count permissions, location scope, an open count and the recorded staff identity. A previously accepted identical request may be acknowledged after handoff; a genuinely unsent entry cannot bypass a closed count.
- Immutable client UUIDs and a server acknowledgement tied to staff, count and UUID prevent duplicate observations after a lost response. Ambiguous attempts remain on the device until confirmed.
- Device times are labeled as device-clock evidence; the server still records its own receipt/audit time. Unknown quantity is distinct from zero.
- IndexedDB holds count identity, the review-name catalogue, drafts and observations. The service worker caches only the data-free `/counts/offline` shell and immutable static assets, never API responses, credentials or sign-in pages. Shared-device users must use personal accounts and the normal logout flow.
- Offline access is limited to prepared physical observations. Sign-in, new sessions, financial work, approvals and stock posting require connectivity. There is no background stock posting or silent sync.

## Verification

Backend coverage checks minimal pack contents, authentication and location scope, timezone-aware capture times, staff attribution, unknown quantity, lost-acknowledgement retry after handoff, closed-count rejection and no stock movement. Browser coverage uses real isolated API records on desktop, phone and iPad WebKit, including offline reload/draft recovery, measured quantity/zero/unknown, lost acknowledgements, account changes, expired sessions and storage failure. The WebKit connection test stops an isolated loopback proxy because Playwright's WebKit offline-emulation switch does not reliably allow service-worker navigation (microsoft/playwright#42775).

Deploy only after all five candidate gates and the five exact-main push gates pass, using the native release runbook and its mandatory verified private database backup. No new migration is needed: capture metadata uses the existing JSON observation field.
