# AGENTS.md — instructions for any coding agent working in this repo

This file is for machines: Hermes, Claude Code, Codex, Cursor, Gemini, or anything else that lands
here. `CLAUDE.md` carries the product rules; this file carries the **commands** and the **invariants**
that keep a helpful-looking change from breaking the deployment.

Written after four separate regressions where a regenerated drop silently undid working configuration.

## The four things that must never regress

Each one has broken this repository at least once. `scripts/guard.sh` checks all of them, and CI runs
it on every push.

```
1  frontend/next.config.js must keep the /api rewrite
   why: it is the whole architecture. One Next.js host rewrites /api to the FastAPI service, which is
   what makes the public tunnel work with no CORS and no ingress. Losing it returns 404 HTML for every
   /api/* request while every pod still reports Ready.

2  frontend/app/page.tsx must NOT exist
   why: a template skeleton page that shadows the real overview. Re-created three times by
   regenerated drops.

3  backend/app/llm/deepseek_provider.py must exist
   why: deleted once by an "Anthropic-only" regeneration. The app builds fine and fails at runtime.

4  backend/pyproject.toml must keep the B008 ignore
   why: B008 is "don't call Depends() in argument defaults", which is *the* FastAPI idiom. Removing
   the ignore turns 167 valid lines into errors and buries the real ones.

5  deploy/k8s, deploy/k8s-staging and scripts/deploy.sh must exist
   why: deleted once by a drop that predated the GitOps conversion. The manifests are the deployment.
```

## Commands

```bash
# backend
cd backend
python -m pytest -q                 # expect: all pass. 302 at the time of writing
python -m mypy app                  # expect: Success: no issues found
python -m ruff check .              # expect: All checks passed

# frontend
cd frontend
npx tsc --noEmit                    # expect: no output
npm run build                        # expect: compiled successfully

# the invariants
./scripts/guard.sh                   # expect: 8 checks, 0 failures
```

**Never report "done" from a command you did not see finish with a zero exit.** In this repo a
success message has been wrong more than once: a file that never got copied, an integrity check that
ran against an empty database, a check whose pattern matched nothing and therefore "passed".

## Deployment rules

```
never  kubectl apply for application changes — commit, and let Argo CD reconcile
never  edit an applied Alembic migration — additive only, new revision instead
never  tag an image with :latest — the tag is the commit SHA
always  run the guard and the four gates before pushing to main
always  state the rollback in the commit message when a change touches deploy/
```

## Style

- Comment the *why*, not the *what*. A comment that restates the code is noise.
- When a fix corrects a mistake, write the mistake into the comment. The next agent reads that first.
- Keep diffs small and single-purpose. A regenerated tree that rewrites 129 files is not a reviewable
  change, and it will revert something.
