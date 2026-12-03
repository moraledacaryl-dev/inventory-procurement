# Counting usability and offline recipe references

## Everyday use

Counts opens with the new-count control and existing count sessions. The complete 344-name catalogue remains available under **Browse all 344 ingredient and prepared-stock names**. Inside an open count, searchable ingredient cards show which names have saved observations. Selecting a card brings the quantity form into view and focuses it; saving returns to search. Unknown, physical zero, actual unit, stock form, batch, lot and expiry keep their existing meanings and supervisor review.

The Inventory shell assigns content to the correct desktop column and uses the full tablet/phone width when the sidebar is a drawer. Inventory Operations tables scroll inside their cards. Shared controls/text are readable with touch-sized actions; iPad fields use 16px text. Sidebar height follows the dynamic viewport. Existing collapse, scrolling memory, permissions, approvals and stock operations are retained.

Open **Recipe library** from navigation or Recipes & Production. A normal recipe catalogue link opens the reading view; **Open costing** retains the analytical workspace.

1. While connected, sign in with your own account and open a recipe.
2. Wait for **Saved on this device**. The opened version, ingredients, recorded preparation notes and available original source pages/photos are copied to this browser automatically.
3. Offline, reopen Recipe library and use **Saved on device**. Each viewed recipe is saved individually; open any needed component versions online as well.
4. Reconnect and refresh to check the current status/version. Retired, missing or no-longer-permitted copies are removed from that account's current library.

Use regular browsing, the same device/browser/account, and do not clear browser data. Storage may be evicted by the browser/device. A saved approval is a snapshot of the last check, not a live release authorization. Approval, production and stock posting require connectivity. A failed storage write keeps online reading available and explicitly says the offline copy was not saved.

## Permissions and source status

Count staff receive recipes.read, which permits approved recipe references without exposing costing, production, approval or inventory mutation endpoints. Other existing recipe-reading roles retain read access. Retired versions are excluded. Draft canonical recipes retain the existing inventory-reading boundary. Draft source references preserve the existing reports/global-review permission and location-scope boundary.

The supplied graph contains 200 source formulas, not 200 approved live recipes. It remains an explicitly unapproved reference library. Original controls and trials are labeled separately; holds and unresolved yield/unit/source checks remain visible. Viewing or caching does not import, approve or activate a recipe, select a POS BOM, change a menu price or post stock. Source pages may contain neighboring/historical recipes; match the shown recipe code. Missing preparation methods, costs, yields, ingredients, conversions, shelf life and allergen verification are never invented.

Knorr commercial stock bases remain the owner's direction. Historical homemade-stock text stays source evidence; it does not release a dilution or revive a homemade-stock recipe.

## Private source bundle

The repository is public. Original handbook page images, photographs and extracted method text must remain outside Git and public frontend assets.

The preparation script backend/scripts/extract_recipe_sources.py reproduces relevant pages and photographs from the owner-supplied R15 ZIP, using an isolated environment with PyMuPDF 1.26.5:

    python backend/scripts/extract_recipe_sources.py /private/path/Hidden_Oasis_Inventory_Material_Graph_R15_Codex.zip --output /private/path/inventory-recipe-sources

The script refuses an output directory within this repository. The output contains 75 relevant handbook pages, three Salad original pages, six original photographs, package SHA-256 and per-file checksums. Source references use physical PDF page positions, preserving original layouts and their trial labels. Inspect rendered pages/photos before installing a revised bundle.

Production defaults to /var/lib/hiddenoasis/inventory-recipe-sources, configurable through RECIPE_REFERENCE_DIR. Install the verified bundle there (or an immutable private directory reached by that symlink), readable by the Inventory backend account only: root/hiddenoasis ownership, directory mode 0750 and file mode 0640. Preserve prior bundles. Verify every checksum before switching the reference path; do not put these files under the Nginx/Next public directory.

Only the authenticated recipe API returns permitted source evidence. Missing, corrupted or checksum-mismatched sources fail with a clear 503; production refuses the synthetic acceptance bundle. The service worker caches the data-free /recipes shell and immutable static assets, never API responses, login pages or credentials. Recipe content is in a separate account-scoped IndexedDB store. Logout/account changes hide other users' copies; online session checks and refresh reapply current access.

Public CI uses visibly synthetic source fixtures. It does not contain or upload the owner's original pages/photos. Recipe API responses omit costs, expected stock, other staff identities and raw reconciliation metadata.

## Validation and release

Use isolated databases/accounts for recipe and physical-count tests. Cover automatic saving, offline reload, source-image decoding, draft/approval labeling, component identities, account switching, storage failure, revoked/retired copies, private-source checksums and no stock side effects. Exercise desktop, phone and iPad WebKit, plus shared Inventory routes and existing counting/POS/production tests. Playwright WebKit needs a real isolated loopback connection outage for service-worker reloads rather than its broken offline emulation switch.

Install/verify the private source bundle before activating the feature. Merge only after the five required candidate workflows pass; wait for all five again on the exact merged main SHA, then use the native release runbook and mandatory verified private database backup. Independently check service/release identity, public health, authenticated recipe/source reads and anonymous access denial. Never create production test counts, recipes or stock postings.
