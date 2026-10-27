# Security notes

## Implemented
- **Authentication:** argon2 password hashes, 12+ character passwords, signed HttpOnly SameSite=Lax session cookie (`COOKIE_SECURE=true` behind HTTPS). Login checks a password hash even for unknown emails so timing does not reveal which emails exist.
- **Authorization:** every query is filtered by `user_id`. Other users' resources return 404.
- **Rate limiting:** login (per IP and per email), registration, AI-backed endpoints, exports, account deletion. In memory, so it is per process: run one API instance or move the limiter to Redis before scaling out.
- **Cross-site request protection:** SameSite cookies plus an Origin check on every POST/PUT/PATCH/DELETE (requests from origins not listed in `CORS_ORIGINS` get 403).
- **Headers:** nosniff, frame denial, no referrer, `Cache-Control: no-store`, HSTS when `COOKIE_SECURE=true`.
- **Uploads:** extension and magic-byte checks, 5 MB cap, unpacked-size cap for DOCX, page cap for PDF, random storage names, never executed or rendered by the server.
- **Untrusted text (resumes and job descriptions):** passed to the LLM only as delimited data, never in the system prompt. Tailoring input is JSON with `<` escaped so it cannot forge a delimiter. LLM output is schema-validated, and tailored text additionally passes the truthfulness validator and an integrity check before approval and export.
- **Privacy:** resume and job content is never written to logs or to the audit log. Logs are JSON, one line per request, with no bodies, headers or query strings.
- **Deletion:** delete a resume, delete a job, or `POST /account/delete` (password confirmed) to remove the user, all rows and all stored files. Earlier audit events are anonymised. `UPLOAD_RETENTION_DAYS` optionally purges original upload files after N days while keeping the structured profile.
- **Production guard:** with `ENVIRONMENT=production` the API refuses to start with a weak or default `SECRET_KEY`, non-HTTPS cookies, SQLite, public API docs, or rate limiting off.

## Job discovery (outbound requests)
- Feed URLs are user-supplied, so fetching them is an SSRF risk. Only http(s) on ports 80/443 is allowed, with no embedded credentials, no internal-looking names, and no host that resolves to a private, loopback, link-local or reserved address. Redirects are followed manually and re-checked at every hop, with size and time limits.
- Feeds containing a DTD or entity declaration are rejected before parsing (entity-expansion attacks). Feed text is HTML-stripped and never rendered as HTML.
- Known limit: DNS is checked separately from the connection, so DNS rebinding is not fully prevented. For strong isolation run the API where it cannot reach private networks.
- Feed content is untrusted. It only reaches the LLM through the same delimited, schema-validated extraction used for pasted job descriptions.
- Discovery never logs in anywhere or bypasses CAPTCHAs, paywalls or anti-bot controls.

## Not implemented (be aware)
- **Encryption at rest:** use an encrypted disk/volume for `/data/storage` and an encrypted PostgreSQL volume or managed database. The app does not encrypt fields itself.
- **Session revocation:** sessions are stateless signed cookies valid for 7 days. Logging out clears the browser cookie but does not invalidate a copy of it. Deleting the account does invalidate it. There is no password change, password reset or email verification yet.
- **Account enumeration:** registration returns 409 for an existing email.
- **LLM provider data handling:** resume and job text is sent to the configured LLM provider. Review its data-retention terms before uploading real documents.
- **Dependencies:** versions are pinned but no automated vulnerability scanning is set up. Enable Dependabot or `pip-audit` in CI.
- **TLS:** terminate HTTPS at a reverse proxy in front of the API and web containers (not included).
