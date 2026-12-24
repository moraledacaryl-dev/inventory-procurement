# Ingredient setup · private review only

The isolated exercise `owner-ingredient-identities` follows Items → Import approved ingredients in Inventory main `2981f7f73160302638201df3f7574c234989f5aa`, tree `94987215581d2dddb41bbb707e746043c5d037f0`. Compare frontend/components/IngredientIdentityImport.tsx and backend/app/services/ingredient_identity_import.py at that revision. The training base is `bf858cfcb4bf1148cfaac40c8ab1983dab34dd70`. This draft is outside graded paths and finals. It does not mark any lesson passed or approved.

## Local review

Use a fresh training data directory. Build the usual standalone training web app with both NEXT_PUBLIC_INVENTORY_TRAINING=1 and NEXT_PUBLIC_INVENTORY_IDENTITY_DRAFT=1. Run the training launcher with INVENTORY_IDENTITY_DRAFT=1. Both draft flags default off. Use loopback ports 3400 (web) and 8400 (training API). From the home page, select the Owner course with a fictional learner. Open the owner draft, watch the captions and answer the question. The supervisor enters the local training manager key in person. Close the tab after practice.

Prelesson video reference — Items → Import approved ingredients → Preview identities → Create approved identities. Matching reviewed footage is pending. The timed text demo has no audio or completion credit. The exercise uses a fixed sample in place of local uploads. Preview twice, confirm once and repeat to see two existing items. The practice session expires after 15 minutes. Restart the training process to discard all temporary sample identities. No production service, approval or learner-history writes are part of this exercise.

Run the usual backend training tests. With Python Playwright installed, run `python scripts/check-identity-draft.py <fresh-training-data-directory> <chromium-executable>` against the local build. This creates fictional training profiles. Use a disposable directory only.
