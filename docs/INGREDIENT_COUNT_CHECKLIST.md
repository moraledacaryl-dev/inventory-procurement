# Visible ingredients for the first physical stocktake

This correction addresses the empty ingredient list in Counts. Deployment of R15 alone did not make its source catalogue visible to Counters. The fix makes all **344 physical-stock candidate names** available from “Browse all 344 ingredient and prepared-stock names” on the Counts home page and directly inside every count:213 purchased ingredients,125 prepared-stock candidates and6 packaging names. Finished-menu references,11 on-demand components and2 non-stocked utilities are excluded from this physical checklist. Anything else can still be recorded through the existing missing-item form.

## Staff workflow

1. Sign in with your personal Counter account, including the owner's separate trial Counter login when practising. Open Counts. Start or continue a saved count first. To browse before opening a count, expand “Browse all 344 ingredient and prepared-stock names”.
2. Start or resume the assigned count at HO-SITE. Record the actual shelf/area so overlapping team assignments can be consolidated.
3. Search the checklist, filter purchased/prepared/packaging stock, and choose the ingredient card. The quantity field opens and receives focus. Enter the actual quantity and unit, product/pack label, physical form, current/trial batch and printed lot/expiry. Use another observation for a different batch, brand or unit. Preserve sealed packs and loose remainder without guessing a conversion. Unknown stays blank;zero requires a physical check.
4. Save each observation. Its recorded status and your search remain visible. Reload or resume to check saved quantities. Unlisted products use Report a missing item or unclear count.
5. When your assigned area is finished, choose Send observations for review. This locks the saved survey in `survey_review` without posting stock. You do not have to pretend every proposed product is stocked or finish all344 names.
6. The supervisor reviews identities/duplicates, units and physical evidence, maps or excludes observations, and uses Return survey for counting with an explanation if another pass is needed. That explanation is saved in the count notes. Mapped canonical lines still require an explicit recount in the verified base unit; observed kg/pack quantities never silently become grams.

## Safety and implementation

Names come from the original bundled R15 graph and are clearly identification candidates. They are not verified SKUs or evidence of stock on hand. The read endpoint returns only review key/name/kind/category and source version/digest, with existing count permission and active-location scope checks. Source formulas, quantities, costs, proposed pack conversions and menu prices are not returned. A selected source key and byte digest are validated and stored in the existing physical-observation JSON; no database migration is needed.

No Item, Recipe, StockBalance, StockDocument, POS mapping or opening balance is created by displaying or recording this checklist. It avoids manufacturing canonical duplicates from review labels. All culinary holds, trial/control separation, POS behavior and maker/approver controls remain. Observation operators are included in the independent count-approval guard. Existing observations keep retry compatibility when the new optional source fields are absent.

Handoff is serialized by the existing count-session row lock; matching retries return the same review state. Writes are blocked after handoff, counters cannot return/approve it, scopes are enforced, and a supervisor can return it for further counting. Normal count posting cannot treat a survey handoff as approval. Database downgrade/restore is not part of this change.

## Validation and release

Backend tests cover all344 names before any Items exist, no secret/formula/cost fields, revoked scopes, zero vs unknown, validated source references, duplicate network retries, raw/prepared separation, handoff locking/no posting, location boundaries, supervisor mapping without unit reinterpretation, return feedback, and independent approval of an observation operator.

A real Chromium test starts from an isolated empty Item catalogue and uses a scoped Counter on desktop/mobile: see names on the landing page, record1.25kg raw garlic and0g prepared paste (synthetic fixtures only), save/reopen, hand over, and return for review. It checks responsive overflow, forbidden stock access, immutable lack of postings and unchanged Item count. Existing browser workflows are also retained.

Authorization: the owner explicitly instructed, "make sure I can see the ingredients ... I wanna make them count now." This is the narrow correction to that live counting workflow. Release must pass all five existing exact-main gates and use the authenticated native runbook with a verified private backup. Do not post real quantities or activate culinary formulations during release verification.
