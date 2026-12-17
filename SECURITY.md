# Security policy
FrostIQ is an early-stage project. Do not expose local mode to the internet.

## Reporting a vulnerability
Please open a private report via GitHub: **Security → Report a vulnerability**. Do not post secrets or exploit details in public issues.

## Design notes
- Device keys are random 256-bit values; only a SHA-256 hash is stored and the key is shown once.
- User passwords are never stored in plain text; tokens are signed and expire; repeated failures lock a user for a minute.
- All user-supplied text is inserted into the page as text, not HTML. Payloads are validated; rejected ones are logged.
- No secrets in the repository: `.env`, certificates, keys and `firmware/**/config.h` are git-ignored.

## Known gaps
- Local mode uses plain HTTP and fixed demo accounts (admin, operator, viewer share one password).
- The audit log is append-only in application code only; a database administrator could still change rows.
- No rate limiting on `POST /api/readings` locally (AWS API throttling is configured but unverified).
- Not penetration tested.
