#!/usr/bin/env bash
# Guard the invariants that four separate regenerated drops have broken.
#
# Design rules, learned the hard way in this repo:
#   - every check ASSERTS that the thing it is inspecting exists, so "file missing" fails instead of
#     silently matching nothing
#   - the script prints the count of checks it ran and fails if that count is not what it expected,
#     so a broken glob cannot look like a pass
#   - each check names the file and the reason, because a CI failure must be actionable at 7am
set -uo pipefail

PASS=0
FAIL=0
EXPECTED=8

ok()   { printf '  \033[32mPASS\033[0m  %s\n' "$1"; PASS=$((PASS+1)); }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n      → %s\n' "$1" "$2"; FAIL=$((FAIL+1)); }

require_file() {
  # require_file <path> <why it matters>
  if [ -f "$1" ]; then ok "exists: $1"; else bad "missing: $1" "$2"; fi
}

require_grep() {
  # require_grep <path> <pattern> <label> <why it matters>
  if [ ! -f "$1" ]; then bad "$3 (file missing: $1)" "$4"; return; fi
  if grep -qE "$2" "$1"; then ok "$3"; else bad "$3" "$4"; fi
}

echo "guard: invariants"
echo

# 1–2. the /api rewrite: the load-bearing configuration of this whole app
require_grep "frontend/next.config.js" "rewrites" \
  "next.config.js still defines rewrites" \
  "without rewrites the single-host tunnel architecture is gone; every /api/* returns 404 HTML while pods stay Ready"

require_grep "frontend/next.config.js" "/api" \
  "the rewrite destination mentions /api" \
  "a rewrites block that does not route /api is not the same rewrite"

# 3. the placeholder that shadows the real overview page
if [ -f "frontend/app/page.tsx" ]; then
  bad "frontend/app/page.tsx must not exist" \
      "this is the template skeleton that shadows the real overview; delete it, do not edit it"
else
  ok "no placeholder page at frontend/app/page.tsx"
fi

# 4. the provider a regenerated drop deleted
require_file "backend/app/llm/deepseek_provider.py" \
  "deleting this builds fine and fails at runtime; it was removed once by an Anthropic-only drop"

# 5. the linter ignore that keeps 167 false errors away
require_grep "backend/pyproject.toml" "B008" \
  "pyproject.toml keeps the B008 ignore" \
  "B008 flags Depends() in argument defaults, which is the FastAPI idiom; without the ignore ruff reports 167 non-errors"

# 6–8. the deployment layer
require_file "scripts/deploy.sh" "the CI-gated deploy script; a drop that predated the GitOps conversion deleted it"
require_file "deploy/k8s/kustomization.yaml" "the production overlay is the deployment"
require_file "deploy/k8s-staging/kustomization.yaml" "the staging overlay is how a change is proven before production"

echo
echo "guard: ran $((PASS+FAIL)) checks, expected $EXPECTED — $PASS passed, $FAIL failed"

if [ "$((PASS+FAIL))" -ne "$EXPECTED" ]; then
  echo "guard: check count is wrong, which means this script did not run what it claims." >&2
  exit 2
fi

if [ "$FAIL" -ne 0 ]; then
  exit 1
fi

echo "guard: all invariants hold"
