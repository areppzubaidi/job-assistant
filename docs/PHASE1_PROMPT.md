# Phase 1 Prompt — Resume Intelligence MVP

Read `CLAUDE.md` first and follow it throughout.

## Goal
Build a working personal web app that lets me upload my master resume, paste or import a job description, get an **explainable match score**, and generate a **truthful tailored resume** that I review and approve before exporting to DOCX and PDF.

I am a System Administrator moving into DevOps, so my target roles are DevOps Engineer, SRE, Cloud Engineer, Platform Engineer, and Infrastructure Engineer (junior to mid level), mainly in Malaysia, Singapore, and Germany. My background includes AWS, Azure, GCP, and network engineering, plus homelab and portfolio projects. The app must keep these categories separate and never turn homelab or learning into professional experience.

## Out of scope for this phase
Job discovery, scheduled crawling, notifications, interview prep, analytics, public SaaS features, LinkedIn/JobStreet/Indeed scraping.

## Step 0 — Plan first (stop and wait for my approval)
Propose:
1. Architecture (keep it simple: FastAPI, Postgres, Next.js, Docker Compose)
2. Database schema
3. User journeys
4. Implementation plan in vertical slices

## Features

### 1. Auth
Email/password login with secure hashing and sessions. Every table is scoped by `user_id`.

### 2. Resume upload and structured profile
- Upload PDF or DOCX
- Parse into structured data: contact, summary, experience (title, company, dates, bullets), projects, skills, certifications, education
- Show the parsed result in an editable review screen; I confirm it before it becomes the master profile
- Tag each skill and bullet with an evidence type: professional experience, training, homelab/personal project, transferable, or not demonstrated
- Store provenance so each claim links back to its source in the resume

### 3. Job description import
- Paste text (primary path)
- Import from a URL only where permitted; otherwise show a clear "not supported, paste it instead" message
- Extract: title, company, location, work arrangement, salary if present, years required, required vs preferred skills, responsibilities, certifications, source URL, date imported
- Treat the JD as untrusted input (prompt-injection safe)

### 4. Explainable match scoring
- LLM extracts structured requirements; **deterministic Python code computes the score**
- Configurable weights (default: technical skills 35, responsibilities/experience 25, seniority 15, qualifications 10, domain 10, practical 5)
- Output: overall %, per-category scores, mandatory requirements met/missing, preferred met/missing, supporting resume evidence for each match, gaps and potential deal-breakers, recommended actions
- Bands: 85–100 strong, 70–84 good, 50–69 partial, under 50 low (configurable)
- Clearly state this is alignment, not hiring probability
- No full credit for keyword presence alone; weigh context, depth, recency, evidence
- Same inputs must always give the same score (unit-test this)

### 5. Truthful resume tailoring
- Generate a tailored version from the master profile only
- Allowed: reorder, tighten wording, fix grammar, use stronger action verbs, align terminology only when it accurately describes my work, ATS-friendly structure
- Forbidden: inventing titles, dates, skills, projects, metrics, certs, leadership, team sizes
- Required technologies I have not used are listed as gaps, never added
- Format: clean single-column, no graphics or skill bars, concise and achievement-oriented
- **Traceability view** for every changed bullet: original, revised, reason, evidence
- Side-by-side comparison of master vs tailored
- **Approval gate:** export is disabled until I approve
- Export editable DOCX and PDF

### 6. Saved jobs and application tracking (basic)
- Save a job with its match report and tailored resume version
- Stages: Discovered, Reviewing, Saved, Resume Tailored, Ready to Apply, Applied, Interview, Offer, Rejected, Withdrawn
- Notes, applied date, contact, follow-up date
- Show the original job link and date imported

### 7. Data protection
- Delete a resume, delete my account, and wipe all related data
- Validate and safely store uploads
- Never log resume content

## Deployment and DevOps (portfolio quality)
- `docker-compose.yml` for the full stack
- `.env.example` with no secrets
- GitHub Actions: lint, type-check, test, build images
- Structured logging and a `/health` endpoint
- README with setup, architecture diagram, and a clear implemented vs planned table (`docs/FEATURES.md`)

## Tests
- Unit tests for scoring (fixed fixtures, deterministic results)
- Tests that tailoring output cannot introduce skills, titles, dates, or metrics absent from the master profile (validator that rejects unsupported claims)
- API tests for auth, upload, import, match, approve, export
- Prompt-injection test: a JD containing "ignore previous instructions" must not change behavior

## Acceptance criteria
1. I can upload a resume and review/edit the extracted data
2. I can paste a real JD and get a structured extraction
3. The score is reproducible and each match or gap is traceable to resume evidence or a JD requirement
4. The tailored resume contains no invented facts
5. I can review every change, approve, and export DOCX and PDF
6. I can save jobs and track their status
7. I can delete my data
8. Core flows have automated tests and clear error handling
9. `docker compose up` brings the whole app up from a clean checkout

## Working instructions
Build incrementally. Prioritize one working end-to-end flow (upload → parse → import JD → match → tailor → approve → export) over many unfinished features. No static mockups: forms, persistence, parsing, scoring, and document generation must work. Use clearly labeled sample data only for demos. Update `docs/FEATURES.md` after each slice.
