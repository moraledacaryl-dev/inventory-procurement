# Staff temporary passwords
New personal Inventory staff accounts and owner-issued temporary resets must
change the password before opening any operational API or preparing offline
copies. Existing staff and owners keep their current login after migration;
owners can issue temporary passwords individually from Count staff. No passwords
are exposed in account responses or audit records. Owners cannot be reset using
the staff control. Changing credentials increments the server-side session
version and revokes every older bearer/cookie session. Existing version-zero
tokens remain valid until expiry for unchanged accounts.

The login routes a pending account to Change password. The account endpoint
returns no operational permissions while the password is pending. The backend
also enforces the gate regardless of the UI. A temporary-login browser clears its
active offline actor without deleting device drafts or saved observations.
Online offline-count and recipe entry revalidate before presenting cached data;
sync revalidates authentication and actor identity. The same account can recover
its saved observations after successful rotation. Offline authorization expires
at the signed-in session's expiry (normally eight hours). An already-authorized,
completely disconnected device cannot learn a remote password reset until
reconnection or its cached session expiry. This unavoidable offline limit is
not a guarantee against device storage access by someone with physical control.
Do not share accounts; provide temporary credentials privately and ask staff to
change them immediately.
