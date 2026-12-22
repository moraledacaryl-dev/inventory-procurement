# Kitchen tutorials
Inventory → Kitchen reference → Kitchen tutorials (also linked from Counts).
Owner: Add tutorial, copy a single embeddable HTTPS YouTube URL and its visible
duration, select named active Inventory accounts, Publish. Staff sign into their
individual accounts and see only their own assignments. An owner can assign
themselves to preview, and archive outdated lessons without losing past results.
Only the owner can publish, archive, list staff, and view all staff progress.
No stock, recipe, or POS write occurs.

The privacy-enhanced YouTube embed is loaded only after Watch/Resume. The
official IFrame API supplies playing state, position, duration and playback rate;
the browser samples contiguous playback while the page is visible. The server
merges distinct watched intervals and rejects seek-sized jumps, impossible
elapsed times, mismatched actor/duration, and non-assignees. Completion requires
95% unique coverage. A reload may lose the last interval; staff can replay it.
An embed error or network failure must not mark a tutorial complete. Because
this relies on a client-observed player, it is not tamper-proof and does not
prove attention or competency. Shared accounts cannot attribute viewing to
individual employees. No staff identifiers are sent as YouTube player arguments.
YouTube may receive ordinary embed traffic (IP, browser, origin). Blocked,
private, live or non-embeddable videos are not supported; choose an accessible
recorded video. The owner-entered duration must match the actual video within
two seconds. Progress is stored per assigned account, not in third-party cookies.

API reference: https://developers.google.com/youtube/iframe_api_reference
