# Private offline kitchen playbook

**Recipe library → Playbook** is the kitchen reading area. It separates the owner's kitchen cards from the production-approved catalogue and the existing global source review. Displaying or publishing a card here does not release it, change costing, add a BOM, or move stock. Trials and holds keep the source label in the list, the cook view, and the offline copy.

## Install an edition (owner, online)

1. Download the private playbook JSON from the source the owner authorized. Never commit the package, recipe images, or real-data test screenshots to this public repository.
2. Open **Recipe library → Install a private playbook edition**, choose the JSON, and select **Publish to kitchen library**. Confirm the edition and card count. Preserve the previous private package for rollback.
3. The JSON is limited to 9 MB and contains its edition label, cook cards, and numbered JPEG reference pages. The app verifies every related-card and source-page link and publishes each edition as one transaction. Re-uploading the identical edition is a no-op. The audit record carries only the edition, count, and digest. Authentication and existing `recipes.read` access gate the cards; only the owner can replace them. The old source-review, stock, and approval permissions are unchanged.
4. An upgrade alone does not upload private content or grant new staff access. Use the normal verified backup and deployment gates. After deployment, verify an anonymous request is denied, a permitted staff account can open and cache the pack, and a non-owner cannot publish.

## Kitchen use

- When connected, sign in on the device you cook with. Tap **Save all playbook cards offline** and wait for the card count to be confirmed. This includes linked batch pages and diagrams, even when a card has not been opened. Individual cards still save on open.
- Reopen **Recipe library** in the same browser/account and use **Playbook**, station search, or **Saved on device**. Ingredients and numbered steps are first; important timings and temperatures are emphasized, and original batch pages are behind a separate jump link. Checkboxes are for the current cooking session only. Use the current release status, not the presence of a cached copy, to determine what may be served.
- Reconnect to browse the latest edition and re-save it when it changes. Offline copies are browser storage and can be evicted. Sign out before handing over a shared station device. No edits, approvals, costing or stock transactions are available from this reader while offline.

Public tests publish a synthetic edition only into the isolated test database. Real packages must stay private.
