# Security and deployment notes

This change adds local persistence and administrator authentication to the console learning project. It is not a hardened internet-facing service.

## Administrator account
- The first run prompts for an administrator username and password.
- Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes, never plaintext.
- Passwords must contain at least 12 characters.
- After five failed attempts for a username, further login is blocked for 15 minutes. The counter and lock expiry are stored in SQLite and survive application restarts.
- A successful login clears the failed-attempt counter. This per-username protection is for the local console, not a substitute for IP/device throttling on a network service.
- Administrators can change their password from menu option 10 after verifying the current password; the new password must be different and satisfy the 12-character minimum.
- Only an administrator account is supported by this console release. Driver and customer workflows are not yet implemented.
- Keep the SQLite database file private and never commit it.

## Operational data
- Driver and delivery records are stored in `delivery_management.db`.
- Writes replace the saved operational snapshot within a SQLite transaction.
- `Repository.backup_to(path)` uses SQLite's online backup API, creates a new backup without overwriting an existing path, and checks integrity.
- `Repository.restore_from(path)` validates integrity and required application tables, creates a temporary database beside the live file, then atomically replaces it. Stop the application before restore; open connections and active processes must not be using the database.
- Backups contain operational records and password hashes. Restrict filesystem access, encrypt backups at rest, keep copies separately, and test restores.

## Before live use
Add database migrations, audited account management, network-aware rate limiting, secure session handling, audit logs, encrypted backups, monitoring, defined retention rules, and a security review. A public web/API deployment also needs TLS, CSRF protections where applicable, input and authorization checks at every endpoint, and recovery procedures. Do not enter real customer or driver personal data until these controls and applicable legal requirements have been reviewed.


## Audit events

Administrator login successes, failures, active-lockout blocks and successful password changes are recorded in the SQLite audit_events table. Audit records must not contain passwords, password hashes, session tokens, or customer-sensitive payloads. Restrict access to the database file and retain audit data according to an explicit operational policy.
