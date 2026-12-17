# Security and deployment notes

This change adds local persistence and administrator authentication to the console learning project. It is not a hardened internet-facing service.

## Administrator account
- The first run prompts for an administrator username and password.
- Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes, never plaintext.
- Passwords must contain at least 12 characters.
- Only an administrator account is supported by this console release. Driver and customer workflows are not yet implemented.
- Keep the SQLite database file private and never commit it.

## Operational data
- Driver and delivery records are stored in `delivery_management.db`.
- Writes replace the saved operational snapshot within a SQLite transaction.
- Back up the database regularly, restrict filesystem access, encrypt backups at rest, and test restores.

## Before live use
Add database migrations, audited account management, login rate limiting and lockout, secure session handling, audit logs, encrypted backups, monitoring, defined retention rules, and a security review. A public web/API deployment also needs TLS, CSRF protections where applicable, input and authorization checks at every endpoint, and recovery procedures. Do not enter real customer or driver personal data until these controls and applicable legal requirements have been reviewed.
