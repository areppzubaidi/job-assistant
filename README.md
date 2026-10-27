# Job Search & Resume Assistant

Personal AI assistant for matching a master resume to job descriptions and producing truthful, approved, tailored resumes. See `CLAUDE.md` for the project rules, `docs/ARCHITECTURE.md` for the design, `docs/PHASE1_PROMPT.md` for scope, and `docs/FEATURES.md` for what actually works.

## Run
```bash
cp .env.example .env      # set POSTGRES_PASSWORD and SECRET_KEY
docker compose up --build
```
- Web: http://localhost:3000
- API: http://localhost:8000 (docs at /docs)

Note: the API image installs LibreOffice (for PDF export), so the first build is large and slow. If you only need DOCX, remove the `apt-get` line from `backend/Dockerfile`; PDF export then returns 503.

## Backend dev
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest && ruff check . && mypy app
```

## Frontend
Next.js 14 (App Router, TypeScript, plain CSS, no UI library). Pages: `/login`, `/` overview, `/resume`, `/jobs`, `/jobs/[id]`, `/tailored/[id]`, `/applications`, `/settings`. It talks to the API at `NEXT_PUBLIC_API_URL` with cookies, so the web origin must be listed in the API's `CORS_ORIGINS`.
```bash
cd frontend && npm install && npm run build   # type-checks everything; fix any errors first
npm run dev
```
The frontend was written without being built or run, so expect to fix a few type errors on the first `npm run build`.

## First-run note
The backend code was written without being run through ruff. Run `ruff check --fix . && ruff format .` once in `backend/` before relying on CI.

## Next step
Slices 0 to 7 plus job discovery and notifications (Phase 2 core) are implemented (see `docs/FEATURES.md`). The web UI is written. Remaining for Phase 1: get backend tests and the frontend build green, then run everything end to end with a real LLM key. Security notes and known gaps are in `docs/SECURITY.md`.
