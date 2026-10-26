# Feature status

| Feature | Status |
|---|---|
| Docker Compose (db, api, web) | Implemented, untested on a clean machine |
| Email/password auth, signed session cookie | Implemented, unit-tested |
| `/health`, `/ready` | Implemented, unit-tested |
| Alembic migration for `users` | Implemented |
| CI (ruff, mypy, pytest, builds) | Implemented, not yet run on GitHub |
| Rate limiting: login (per IP and per email), registration, AI endpoints, exports, account deletion | Implemented (in-memory, single instance), unit-tested |
| Resume upload (PDF/DOCX), text extraction, LLM parse to structured draft | Implemented, unit-tested with a fake LLM. Real Anthropic call NOT yet tested |
| Versioned master profile with required evidence types | Implemented, unit-tested |
| Upload, parse, review/edit and confirm UI (`/resume`) | Implemented, NOT yet built or run |
| Scanned/OCR PDFs | Not supported |
| JD paste import, LLM requirement extraction, editable requirements, dedup by content hash | Implemented, unit-tested with a fake LLM. Real LLM call NOT yet tested |
| URL import of job pages | Not supported (paste only) |
| Deterministic scoring engine (configurable weights, evidence multipliers, bands, preferences) | Implemented, unit-tested |
| Match reports with snapshots, `/matches/{id}/verify` reproducibility check | Implemented, unit-tested |
| Semantic (non-lexical) matching of responsibilities/domain/qualifications | Planned. Currently shared-key-term matching, flagged as such in every report |
| Job paste, requirement editing, match report UI (`/jobs`, `/jobs/[id]`) | Implemented, NOT yet built or run |
| Tailoring suggestions (reword + reorder only), truthfulness validator, per-change review, edit with asserted evidence, approval gate, integrity check | Implemented, unit-tested with a fake LLM. Real LLM suggestions NOT yet tested |
| Summary/headline tailoring | Not supported (master summary is used unchanged) |
| Tailoring review UI: per-change accept / keep original / edit, blocked-change explanations, approve, side-by-side with highlights (`/tailored/[id]`) | Implemented, NOT yet built or run |
| DOCX export of the approved resume (single column, A4, ATS-friendly; unproven items excluded; professional vs homelab vs training sections) | Implemented, unit-tested by parsing the generated file |
| PDF export via LibreOffice (in the Docker image) | Implemented; PDF conversion test only runs where LibreOffice is installed; otherwise tested with a fake converter |
| Export gate: only approved resumes, re-verified against the master at export time | Implemented, unit-tested |
| Download and delete exports | Implemented |
| Export/download UI (DOCX and PDF buttons on the tailored page) | Implemented, NOT yet built or run |
| Application tracking: 11 stages, event history, notes, contact, follow-up dates, reminders (overdue / due soon), stage summary, latest match score | Implemented, unit-tested |
| Stage rules: `resume_tailored` needs a linked tailored resume, `ready_to_apply` needs an approved one | Implemented, unit-tested |
| The app never submits applications or contacts anyone | By design: tracking only records what you do |
| Reminder delivery (email/in-app notifications) | Planned for Phase 2 (reminders are queryable via `/applications/reminders`) |
| Tracking board UI with follow-up reminders (`/applications`) | Implemented, NOT yet built or run |
| Delete a resume, delete the whole account (password confirmed; rows and files removed; audit trail anonymised) | Implemented, unit-tested |
| Retention policy for original uploads (`UPLOAD_RETENTION_DAYS`, run at startup or via `python -m app.retention`) | Implemented, unit-tested |
| Audit log of security-relevant actions (no content), viewable at `/account/audit` | Implemented, unit-tested |
| Security headers, cross-origin request blocking, request ids, JSON access logs without bodies | Implemented, unit-tested |
| Production config guard, docs toggle, timing-safe login | Implemented, unit-tested |
| Upload safety: magic-byte check, size cap, unpacked-size cap, PDF page cap | Implemented, unit-tested |
| Encryption at rest | Not implemented in the app: use an encrypted volume/disk and a managed encrypted database |
| Server-side session revocation / password change / email verification | Not implemented |
| Redis-backed rate limiting for multi-instance deployments | Planned |
| Job discovery, notifications | Out of scope until Phase 2 |
| Settings UI: scoring weights, preferred countries/arrangements, activity log, account deletion (`/settings`) | Implemented, NOT yet built or run |
| Login/register, session gate, dark/light theme, responsive layout | Implemented, NOT yet built or run |
| Frontend automated tests | Not written |
