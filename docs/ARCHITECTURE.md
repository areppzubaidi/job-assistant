# Step 0 — Architecture, Schema, Journeys, Plan (Phase 1)

Status: **proposal, awaiting approval.** Scope: Phase 1 resume intelligence only.

---

## 1. Architecture

### Components
```mermaid
flowchart LR
  UI[Next.js UI] -->|REST + session cookie| API[FastAPI]
  API --> DB[(PostgreSQL)]
  API --> FS[(File store: local volume, S3-compatible later)]
  API --> LLM[LLMProvider abstraction]
  API --> DOC[Doc service: python-docx + LibreOffice headless]
```

Single backend service, single database. No Redis or Celery in Phase 1. Long operations (parse, extract, tailor) run as FastAPI background tasks, with status stored on the row and polled by the UI. A job-queue interface sits behind a thin `TaskRunner` so Celery or APScheduler can replace it in Phase 2 without touching business logic.

### Backend modules
| Module | Responsibility |
|---|---|
| `auth` | Email/password (argon2), session cookies, CSRF protection |
| `resume_ingest` | Validate upload, extract text (PDF/DOCX), LLM structured parse, produce draft profile |
| `profile` | Master profile CRUD, evidence typing, immutable versions |
| `jobs` | Paste/URL import, LLM requirement extraction, normalization |
| `scoring` | **Pure Python**, deterministic, no LLM calls |
| `tailoring` | LLM proposes edits, validator enforces truthfulness |
| `validator` | Rejects any claim not supported by the master profile |
| `export` | DOCX build, PDF conversion |
| `tracking` | Saved jobs, stages, notes, reminders |
| `llm` | Provider interface, retries, schema validation, prompt templates |
| `audit` | Append-only audit events |

### The key design rule: LLM extracts, code decides
```mermaid
flowchart TD
  R[Master profile v N] --> S
  J[Job description, untrusted] -->|LLM extraction, schema-validated| Q[Structured requirements]
  Q --> S[Scoring function, pure Python]
  C[Scoring config + algorithm_version] --> S
  S --> M[Match report: score, per-category, evidence links]
  M --> T[Tailoring: LLM proposes bullet edits]
  T --> V[Validator: every claim must map to profile evidence]
  V --> A[User review and approval]
  A --> E[DOCX + PDF export]
```

- LLM output is always parsed against a Pydantic schema. Invalid output is retried, then fails visibly. It is never patched silently.
- A match report stores the profile version, scoring config snapshot, algorithm version, and the extracted requirements, so any score can be reproduced.
- The job description is passed only as delimited user-content data, never in the system prompt. Extraction runs with no tools and no ability to act, so prompt injection has nothing to hijack.

### Scoring (default weights, configurable)
| Category | Weight |
|---|---|
| Technical skills | 35 |
| Responsibilities / experience | 25 |
| Seniority / years | 15 |
| Qualifications / certs | 10 |
| Domain | 10 |
| Practical (location, arrangement) | 5 |

- Each requirement gets a status: `met`, `partial`, `missing`, or `not_applicable`.
- Credit per skill depends on evidence type and recency. For example: professional use is full credit, homelab or project is partial, training only is lower, none is zero. The multipliers live in config and are shown to the user.
- Categories with no applicable requirements are excluded and the remaining weights renormalized. The report states which were excluded and why.
- Any missing **mandatory** requirement is listed as a flagged gap regardless of the overall score.

### Truthfulness validator (tailoring)
For each proposed revised bullet:
1. It must reference one or more source bullet or skill IDs from the master profile.
2. Extract entities from the revised text (technologies, numbers, titles, dates, certs) and check each exists in the referenced evidence. Any new entity means **reject**.
3. Numbers and metrics must match the source exactly.
4. Job titles, employers, dates, and education are read only and rendered from the profile, never from LLM output.
5. Required technologies absent from the profile are never inserted, only reported as gaps.

Rejected changes are shown to the user as blocked, with the reason. Accepted changes still require explicit approval.

### Security
- Auth on every route. Every query filters by `user_id` through a repository layer (no raw unscoped queries).
- Uploads: allowlist PDF/DOCX, size cap, magic-byte check, random storage keys, no execution, no server-side rendering of embedded content.
- Secrets from env only. TLS at the proxy. Encrypted volume or bucket at rest. Sensitive profile fields encrypted at the application level.
- Rate limiting on auth and LLM-backed endpoints.
- Logs are structured JSON and never contain resume or JD content.
- Deletion: delete resume, delete account, cascade to files and rows, with an audit record that holds no personal content.

### Deployment (Phase 1)
Docker Compose with services `web`, `api`, `db`, and a reverse proxy (Caddy). GitHub Actions runs ruff, mypy, pytest, frontend lint/test, and image builds. `/health` and `/ready` endpoints. Terraform arrives later.

---

## 2. Database schema

Conventions: UUID primary keys, `user_id` on every user-owned table, `created_at` / `updated_at` timestamps, soft schema evolution through Alembic migrations.

### Identity
**users**: id, email (unique), password_hash, created_at, deleted_at

### Resume and master profile
**resume_uploads**: id, user_id, storage_key, original_filename, mime, size_bytes, sha256, status (`uploaded|parsing|parsed|failed`), parsed_json, error, created_at

**resume_profiles**: id, user_id, current_version, confirmed_at

**profile_versions**: id, profile_id, version (int), snapshot_json, source_upload_id, confirmed_at
Immutable. Edits create a new version, which keeps old match reports reproducible.

**profile_entries**: id, profile_version_id, kind (`experience|project|education|certification|summary`), title, organization, location, start_date, end_date, is_current, evidence_type, position

**profile_bullets**: id, entry_id, text, evidence_type, position, source_span (offset into the original upload)

**verified_skills**: id, profile_version_id, name, normalized_name, category, evidence_type, years_used, last_used, supporting_entry_ids[]

`evidence_type` enum: `professional | training | homelab_project | transferable | not_demonstrated`. Required on every skill, bullet and entry, with no default.

### Jobs
**jobs**: id, user_id, title, company, location, country, work_arrangement, salary_min, salary_max, currency, years_required, employment_type, posted_date, deadline, source_type (`manual_paste|url_import|...`), source_url, raw_text, content_hash, imported_at, last_verified_at

**job_requirements**: id, job_id, text, normalized_skill, kind (`mandatory|preferred`), category (`skill|responsibility|seniority|qualification|domain|practical`), min_years

Unique index on (user_id, content_hash) for deduplication of identical imports. Fuzzy dedup comes with Phase 2 discovery.

### Matching
**scoring_configs**: id, user_id, weights_json, evidence_multipliers_json, bands_json, algorithm_version, is_default

**match_reports**: id, user_id, job_id, profile_version_id, scoring_config_snapshot_json, algorithm_version, overall_score, category_scores_json, band, excluded_categories_json, flagged_gaps_json, created_at

**match_evidence**: id, report_id, requirement_id, status (`met|partial|missing|not_applicable`), credit (0 to 1), evidence_refs_json (skill IDs and bullet IDs), explanation

### Tailoring and export
**tailored_resumes**: id, user_id, job_id, report_id, profile_version_id, status (`draft|in_review|approved|exported`), approved_at, created_at

**tailored_changes**: id, tailored_resume_id, source_bullet_id, original_text, revised_text, reason, evidence_refs_json, validator_status (`passed|rejected`), validator_notes, user_decision (`pending|accepted|rejected|edited`)

**exports**: id, tailored_resume_id, format (`docx|pdf`), storage_key, sha256, created_at
Export is only allowed when status is `approved`, enforced in the service layer and with a DB check.

### Tracking
**applications**: id, user_id, job_id, tailored_resume_id (nullable), stage, applied_at, contact_name, contact_email, notes, follow_up_at, outcome, updated_at

**application_events**: id, application_id, from_stage, to_stage, note, at

### Audit
**audit_events**: id, user_id (nullable after deletion), action, entity_type, entity_id, metadata_json (no content), at

### Deliberately deferred
`job_sources`, `search_profiles`, `notifications`, `saved_job` as separate entity (an `applications` row at stage `Saved` covers Phase 1).

---

## 3. Key user journeys

1. **Onboard**: sign up, upload resume, review parsed data, correct it, tag evidence types, confirm. This creates profile v1.
2. **Evaluate a job**: paste JD, review extraction, see the score and breakdown, read gaps and evidence.
3. **Tailor**: generate, review the diff list (original, revised, reason, evidence), accept, reject or edit each, view side by side with the master.
4. **Approve and export**: approve, download DOCX and PDF, and the job moves to `Ready to Apply`.
5. **Track**: move through stages, add notes, contact and follow-up date.
6. **Update profile**: edit the master, which creates a new version. Old reports stay tied to their original version, and the UI offers a re-score.
7. **Delete**: remove a resume or the whole account.

---

## 4. Implementation plan (vertical slices)

| Slice | Delivers | Done when |
|---|---|---|
| 0 | Repo, Docker Compose, CI, `/health`, migrations, auth | `docker compose up` works, CI green |
| 1 | Upload + parse + profile review + versioning | Real resume parsed, edited, confirmed |
| 2 | JD paste + requirement extraction | Real JD gives reviewable structured requirements |
| 3 | Scoring engine + report UI | Deterministic score, fixtures pass, evidence links shown |
| 4 | Tailoring + validator + traceability UI | Injected fake claim is rejected in tests |
| 5 | Approval gate + DOCX/PDF export | Export blocked until approved |
| 6 | Tracking board | Stages, notes, reminders |
| 7 | Deletion, hardening, docs | Delete works, README and `FEATURES.md` complete |

Order is chosen so slice 3 (scoring) is testable early and the riskiest piece, the validator in slice 4, gets the most attention.

---

## 5. Decisions to confirm before building

1. **LLM provider** for extraction and tailoring (Claude API recommended, behind the abstraction).
2. **PDF export path**: LibreOffice headless (higher fidelity, bigger image) vs a direct PDF library (smaller, less faithful). Recommendation: LibreOffice.
3. **Resume template**: one clean single-column template for Phase 1.
4. **Hosting target** after local: your homelab VM, or a cloud VM (a good place to show Terraform later).
5. **URL import**: ship paste-only in Phase 1, or also try URL fetch for company career pages that allow it. Recommendation: paste-only first.
6. **Single user vs open signup** on a hosted instance. Recommendation: invite-only or single user for now.

---

## 6. Risks

| Risk | Mitigation |
|---|---|
| PDF parsing quality varies | Mandatory human review screen before the profile is confirmed |
| LLM invents facts while tailoring | Validator plus approval gate plus tests with planted fake claims |
| Scores feel arbitrary | Every score links to requirement-level evidence and shows the config |
| Prompt injection via JD or resume | Delimited untrusted input, schema-only outputs, no tools during extraction |
| Scope creep into discovery | `CLAUDE.md` scope rule, deferred tables listed above |


---

## Slice 1 deviation
The confirmed master profile is stored as an immutable JSON snapshot per version (`profile_versions.snapshot_json`) instead of normalized `profile_entries`, `profile_bullets` and `verified_skills` tables. Every entry, bullet and skill carries a server-generated stable `id` inside the snapshot, so match evidence and tailoring changes can reference them. Normalize later only if querying across profile items becomes necessary.

## Slice 2-3 deviations
- Match results (per-requirement status, credit, explanation, evidence refs) are stored as JSON on `match_reports.result_json` together with full snapshots of the job facts, requirements and scoring config, instead of a separate `match_evidence` table. `POST /matches/{id}/verify` recomputes from the snapshots to prove reproducibility.
- The scoring clock is injected (`as_of`), so results never depend on the current date at recompute time.

## Slice 4 notes
- The LLM may only (a) reword existing bullets and (b) reorder bullets within an entry and skills. It cannot touch titles, employers, dates, summary, contact details, evidence types, or add/remove bullets or skills.
- `validator.py` blocks any rewrite that adds numbers, quantity words, technologies, new proper nouns or acronyms, leadership/ownership words, or mostly new content. Other new wording becomes a warning. The validator is heuristic: it errs toward blocking, and a blocked change can be replaced by the user's own wording.
- A user-edited bullet that still adds new claims is accepted only with `asserted_evidence` (what supports it). It is stored and marked `user_asserted` so it stays visible.
- `verify_final` re-checks the assembled resume against the master at approval time: only approved bullet texts and ordering may differ. Anything else returns 409.
- Untrusted data is passed to the LLM as JSON with `<` escaped, so it cannot close or forge a delimiter tag.

## Slice 5 notes
- Export renders only from `tailored_resumes.approved_snapshot`, and re-runs `verify_final` against the master profile first, so a tampered or stale snapshot cannot be exported.
- The renderer drops anything marked `not_demonstrated` and keeps professional experience, personal/homelab projects, additional/training and skills in separate, labelled sections.
- PDF is produced by converting the DOCX with LibreOffice headless, so the PDF and DOCX always match. The converter is a FastAPI dependency (`get_pdf_converter`), which keeps it replaceable and testable.
- Exported files live in the same storage directory as uploads and are deleted with the export, the job, or (later) the account.

## Slice 6 notes
- One application per (user, job). Every stage change is appended to `application_events` with an optional note, so history is never overwritten.
- Stage rules tie tracking to the truthfulness workflow: `ready_to_apply` is only reachable with an approved tailored resume for the same job. Any other stage can be set freely.
- `PATCH` uses explicit-null semantics, so optional fields (follow-up date, notes) can be cleared without touching the others.
- `/applications/reminders` is a plain query for now. Phase 2 will turn it into scheduled notifications.

## Slice 7 notes
- `AuditEvent.user_id` is intentionally not a foreign key: on account deletion it is set to NULL, so the trail stays but is no longer linked to a person.
- Account deletion runs as ordered bulk deletes in one transaction; stored files are removed only after the commit succeeds.
- The security layer (origin check, headers, request id, access log) is a plain ASGI middleware, so it does not interfere with FastAPI background tasks.
- `create_app()` builds the app from current settings, which keeps the docs toggle and production guard testable.

## Phase 2: discovery and notifications
- Sources are RSS/Atom feeds only (`feeds.py`, `safe_fetch.py`). Polling (`discovery.poll_source`) dedupes items per user, matches them against enabled search profiles by keyword, age and exclusions, then notifies. Nothing is scored until the user imports an item, unless a profile opts into auto-scoring with a minimum score.
- Auto-scoring reuses the existing pipeline unchanged (LLM extracts requirements, deterministic code scores), so a discovered job is scored exactly like a pasted one. It is capped per run (`AUTO_ANALYSE_MAX_PER_RUN`) to bound LLM cost.
- Notifications are deduplicated by `(user_id, dedupe_key)` in the database, so re-polling or re-running a cycle never repeats one. Daily digests use a per-day key. Email is an optional extra on top of the in-app record.
- The scheduler is a single asyncio loop in the API process (`DISCOVERY_ENABLED`). Run one API instance, or move polling to a separate worker before scaling out.

## Insights (skill gaps, roadmap, analytics)
- Skill demand is counted per job (a skill mentioned twice in one job counts once; mandatory if any mention is mandatory) and weighted 2 per mandatory job and 1 per preferred job.
- Each demanded skill is assessed with the scoring engine's own skill evaluator, so the roadmap and the match reports can never disagree about what counts as evidence.
- Priority = demand weight x (1 - credit). Readiness = demand-weighted average credit.
- The roadmap only reads the profile. Learning status lives in its own table and never edits the profile: marking something done just reminds you to add it as homelab or training evidence, and to re-run your matches.

## Application documents and interview prep
- Cover letters and recruiter messages follow the same discipline as tailoring: the LLM only receives the user's evidence (with evidence types) and a do-not-claim list, its output is schema-checked, and `doc_validator` blocks anything not traceable to the profile or the job posting (numbers, quantity words, leadership words, technologies, new names). Computed years of professional experience are the one allowed derived number.
- A user can keep a flagged claim only by stating what supports it. That statement is stored and shown as "user asserted". Approval is required before download.
- Interview prep has no LLM on purpose: talking points are the user's own bullets and skills looked up by id from the evidence in their latest match report, so they cannot be fabricated. Gaps get an honest scaffold, never an answer.
