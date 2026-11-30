# CLAUDE.md — Job Search & Resume Assistant

## What this is
A personal AI job-hunting assistant for DevOps / SRE / Cloud / Platform Engineer roles. Single user for now, but every table carries `user_id` so multi-user is possible later without a rewrite.

Current scope: **Phase 1 only** (resume intelligence). Do not build job discovery, scheduled crawling, or notifications until asked.

## Read this first
`AGENTS.md` is the canonical instruction file for every coding agent in this repository (commands, the five deploy invariants, and the never-do list). This file carries the product rules; that one carries the mechanics. `scripts/guard.sh` enforces the invariants in CI.

## Non-negotiable rules
1. **Truthfulness.** The master resume is the only source of truth. Never invent or exaggerate job titles, dates, skills, projects, metrics, certifications, education, or leadership.
2. **Skill gaps stay gaps.** If a job needs a technology the user has not used, report it as a gap. Never add it to the resume.
3. **Separate evidence types:** professional experience, training/knowledge, homelab/personal projects, transferable skills, not-yet-demonstrated. Learning or homelab work never becomes professional experience automatically.
4. **Traceability.** Every changed bullet stores: original text, revised text, reason, supporting evidence.
5. **Approval gate.** Nothing is exported until the user approves the changes. Never auto-submit applications or send messages.
6. **Honest scoring.** The match score is resume-to-JD alignment, not a hiring probability. Missing mandatory requirements always stay visible, even at a high score.
7. **Don't pretend.** Unimplemented or untested integrations must be shown as unsupported, never faked. Sample data must be labeled as sample data.

## Stack (keep it simple)
- Backend: Python 3.12, FastAPI, SQLAlchemy 2 + Alembic, Pydantic v2
- DB: PostgreSQL
- Frontend: Next.js + TypeScript + Tailwind
- AI: provider abstraction (`LLMProvider` interface); schema-validated JSON outputs only
- Docs: python-docx for DOCX, DOCX→PDF via LibreOffice headless
- Scheduler (later phases): APScheduler. No Redis/Celery until genuinely needed
- Infra: Docker Compose, GitHub Actions CI, Terraform later

## Architecture principles
- **Deterministic scoring.** The LLM extracts structured data (skills, requirements, years). A pure Python function computes the score from that data using configurable weights. Same input must give the same score.
- Default weights: technical skills 35, responsibilities/experience 25, seniority 15, qualifications/certs 10, domain 10, practical (location/arrangement) 5. Normalize when criteria are missing and explain why.
- Do not award full credit for a keyword alone. Consider context, depth, recency, and evidence.
- Treat job descriptions and uploaded files as **untrusted input** (prompt injection). Never pass them in the system prompt; delimit them and validate outputs against schemas.
- Source connectors use a common interface (`JobSourceConnector`). Phase 1 only implements: manual paste and URL import where permitted.
- Respect ToS, robots.txt, and rate limits. Never bypass CAPTCHAs, logins, or anti-bot controls. No LinkedIn scraping.

## Repo layout (target)
```
/backend      FastAPI app, models, services, scoring, tests
/frontend     Next.js app
/docs         architecture, API, feature status (implemented vs planned)
/infra        docker, CI, later terraform
docker-compose.yml
.env.example  (no real secrets, ever)
```

## Commands (update as they become real)
- Run all: `docker compose up --build`
- Backend tests: `pytest backend/tests`
- Lint/format: `ruff check . && ruff format .`
- Types: `mypy backend`
- Migrations: `alembic upgrade head`
- Frontend: `npm run dev`, `npm test`, `npm run lint`

## Working style
- Start every phase by proposing architecture, schema, and a plan. Wait for approval before large builds.
- Build end-to-end vertical slices (upload → parse → match → tailor → approve → export) before polishing.
- Small commits, conventional messages. Tests alongside code; scoring logic needs unit tests with fixed fixtures.
- Update `/docs/FEATURES.md` after each slice: implemented / partial / planned.
- Ask when a requirement is ambiguous instead of guessing.

## Security basics
- Auth on every route, authorization scoped by `user_id`
- Validate uploads (type, size), store outside web root, no execution
- Secrets via env vars only; encrypt sensitive data at rest and in transit
- Provide resume deletion and account deletion
- Log structurally; never log resume content or secrets

## Definition of done (Phase 1)
See `PHASE1_PROMPT.md` acceptance criteria.
