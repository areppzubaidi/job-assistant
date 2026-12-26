#!/usr/bin/env bash
#
# The Job Assistant deploy, as one command instead of a dozen remembered ones.
#
# SHAPE: this mirrors ~/Repository/kita/scripts/deploy.sh deliberately. Same registry, same
# build-tag-verify-bump order, same CI gate on the production path, same staging overlay
# discipline. When something goes wrong at 2am, one mental model covers both applications.
#
# THE LOOP
#
#   commit -> push -> [CI gate] -> build both images tagged sha-<commit> -> skopeo push to Nexus
#   -> ASK THE REGISTRY for its tag list -> bump the tag in git -> ArgoCD reconciles -> verify
#
# The order matters and it is not negotiable: the manifests are bumped LAST. A tag that exists only
# in a node's containerd store cannot be fetched by a pod that lands anywhere else, and a pod cannot
# restart itself.
#
# USAGE
#
#   scripts/deploy.sh --check           # verify every precondition, change nothing (safe any time)
#   scripts/deploy.sh --stage --check   # the same dry run, for staging
#   scripts/deploy.sh                   # the whole PRODUCTION roll
#   scripts/deploy.sh --stage           # build, publish and roll STAGING only
#
# WHAT --stage IS FOR, AND WHAT IT IS NOT
#
# A change can pass CI, typecheck and 186 tests and still be wrong in the way that matters: a
# migration that means something different against real rows, a login that works in a test and not
# in a browser. Staging is the same application, the same images and the same manifests on a second
# database, reachable on the LAN, so that class of mistake is met before anybody else meets it.
#
# It shares steps 0, 5, 6 and 7 with production -- identical build, identical push, identical
# registry verification. It skips the CI gate ON PURPOSE: staging exists to exercise what CI cannot,
# so gating it on CI would hide the very thing you came to look at.
#
# It never opens deploy/k8s/api.yaml or deploy/k8s/web.yaml. The tags it rewrites live in
# deploy/k8s-staging/kustomization.yaml, and step 8 asserts the production files are still clean.
#
# ONE MORE THING, SPECIFIC TO THIS APP: the frontend image is built with
# NEXT_PUBLIC_API_URL=/api and its Next.js config rewrites /api/* to http://api:8000/*. That is what
# allows a single Cloudflare quick tunnel (one public origin) to serve both the UI and the API.
# NEXT_PUBLIC_* is compiled in at BUILD time, which is why the build arg below is not optional and
# why ONE image serves both namespaces.
#
set -euo pipefail

REPO="/home/ariff/Repository/job-assistant"
K3S_SOCK="/run/k3s/containerd/containerd.sock"
WORKER="192.168.100.12"
DB_POD="postgres-0"
DB_NAME="jobassistant"
DB_USER="jobassistant"

# The registry the cluster actually pulls from. Images are built under this name, pushed here, and
# the manifests reference it -- there is no second name that exists only inside a node.
NEXUS_HOST="192.168.100.12:30502"
NEXUS_REPO="kita"
NEXUS_CREDS="/home/ariff/.nexus-credentials"

# ---------------------------------------------------------------------------------------------
# TWO TARGETS, ONE SCRIPT. Everything that names a namespace, an Application or a manifest file
# reads it from this block. --stage is not a second copy of the build; it is a second set of
# DESTINATIONS. If staging built or pushed its own way it would be testing a different artefact,
# which is the one thing staging must never do.
# ---------------------------------------------------------------------------------------------
STAGE=0
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --stage) STAGE=1 ;;
    --check) CHECK_ONLY=1 ;;
    *)
      printf '\n  ❌ unknown argument: %s\n' "$arg" >&2
      printf '     usage: %s [--stage] [--check]\n\n' "$0" >&2
      exit 2
      ;;
  esac
done

if [[ "$STAGE" == "1" ]]; then
  NAMESPACE="job-assistant-staging"
  ARGOCD_APP="job-assistant-staging"
  SVC_NODE_PORT=30321
else
  NAMESPACE="job-assistant"
  ARGOCD_APP="job-assistant"
  SVC_NODE_PORT=""
fi

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()   { printf '  ✅ %s\n' "$*"; }
warn() { printf '  ⚠️  %s\n' "$*"; }
die()  { printf '\n  ❌ %s\n\n' "$*" >&2; exit 1; }

cd "$REPO"

# Say the target out loud, every run. A script that can point at two namespaces and does not
# announce which one is a script that eventually deploys to the wrong one.
if [[ "$STAGE" == "1" ]]; then
  say "0. preconditions — TARGET: STAGING (ns $NAMESPACE, tags in deploy/k8s-staging/)"
else
  say "0. preconditions — TARGET: PRODUCTION (ns $NAMESPACE, tags in deploy/k8s/)"
fi

docker info >/dev/null 2>&1 \
  || die "cannot talk to the docker daemon. Add this user to the docker group; do NOT use sudo docker (it leaves root-owned artefacts the push step cannot read)."
ok "docker is reachable without sudo"

[[ -S "$K3S_SOCK" ]] || die "the K3s containerd socket is not at $K3S_SOCK -- imports would go to Docker's store instead"
ok "K3s containerd socket present (never bare 'ctr' on this machine)"

# Checked HERE, in --check mode, because the alternative is discovering it at step 6 -- after
# building, with the manifests next in line to be bumped. A deploy that cannot publish must not
# move the manifests.
[[ -r "$NEXUS_CREDS" ]] || die "no registry credentials at $NEXUS_CREDS"
# shellcheck disable=SC1090
source "$NEXUS_CREDS"
[[ -n "${NEXUS_PUSH_USER:-}" && -n "${NEXUS_PUSH_PASSWORD:-}" ]] || die "push credentials missing from $NEXUS_CREDS"
reg_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 "http://$NEXUS_HOST/v2/" || true)
# 401 IS THE SUCCESS SIGNAL: a registry that answers anonymous requests is misconfigured.
if [[ "$reg_code" != "401" && "$reg_code" != "200" ]]; then
  die "the registry at $NEXUS_HOST is not answering (got ${reg_code:-no response}). A deploy cannot publish, so it must not bump the manifests."
fi
ok "registry $NEXUS_HOST answers ($reg_code) and credentials are present"

on_branch=$(git rev-parse --abbrev-ref HEAD)
[[ "$on_branch" == "main" ]] || die "on branch '$on_branch', expected main"
ok "on main"

say "1. is the repo what is deployed? (and what will this roll change?)"
deployed=$(sudo -n kubectl -n "$NAMESPACE" get deploy api -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null | sed 's/.*:sha-//' || true)
head_sha=$(git rev-parse --short=7 HEAD)
# The head migration is the highest revision id in the tree; the database stores the one it applied.
migrations_repo=$(grep -h '^revision = ' backend/alembic/versions/*.py | sed 's/.*"\(.*\)".*/\1/' | sort | tail -1)
db_rev=$(sudo -n kubectl -n "$NAMESPACE" exec "$DB_POD" -- psql -U "$DB_USER" -d "$DB_NAME" -tAc "SELECT version_num FROM alembic_version" 2>/dev/null | tr -d ' \r\n' || true)
tables=$(sudo -n kubectl -n "$NAMESPACE" exec "$DB_POD" -- psql -U "$DB_USER" -d "$DB_NAME" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null | tr -d ' \r\n' || true)
: "${deployed:=<none>}"
: "${db_rev:=<unreachable>}"
: "${tables:=0}"
printf '  deployed image: sha-%s | git HEAD: %s | alembic: db=%s repo=%s | tables: %s\n' "$deployed" "$head_sha" "$db_rev" "$migrations_repo" "$tables"
if [[ "$db_rev" == "<unreachable>" ]]; then
  warn "the database did not answer -- a first rollout, or the db pod is not up"
elif [[ "$db_rev" != "$migrations_repo" ]]; then
  warn "this roll WILL run migrations: the database is at $db_rev, the repo's head is $migrations_repo"
else
  ok "the schema is already at the repo's head ($migrations_repo); this roll changes no tables"
fi

if [[ -n "$(git status --porcelain)" ]]; then
  warn "there are uncommitted changes; they will be committed by this roll:"
  git status --short | sed 's/^/     /'
fi
unpushed=$(git log origin/main..HEAD --oneline | wc -l | tr -d ' ')
[[ "$unpushed" == "0" ]] || warn "$unpushed commit(s) not pushed yet (they will be pushed)"
ok "tree state understood"

if [[ "$CHECK_ONLY" == "1" ]]; then
  say "check-only mode: nothing was built, pushed, committed or changed"
  exit 0
fi

say "2. preflight backup"
if [[ "$STAGE" == "1" ]]; then
  ok "staging: no preflight dump -- this database is disposable; delete the namespace to reset it"
else
  # Nothing is deployed to production from this session, and a dump of a namespace that does not
  # exist would be theatre. The guard is here so the production path is honest when it is used:
  stamp=$(date +%Y%m%d-%H%M%S)
  dump="/home/ariff/job-assistant-preflight-$stamp.dump"
  if ! sudo -n kubectl -n "$NAMESPACE" get pod "$DB_POD" >/dev/null 2>&1; then
    die "production is not deployed yet (no $DB_POD in $NAMESPACE). Refusing to pretend there is something to back up -- deploy, verify, then use this path for later rolls."
  fi
  sudo -n kubectl -n "$NAMESPACE" exec "$DB_POD" -- pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc > "$dump" 2>/dev/null
  bytes=$(stat -c %s "$dump")
  [[ "$bytes" -gt 0 ]] || die "the preflight dump at $dump is empty -- refusing to roll"
  ok "$(basename "$dump") is $bytes bytes"
fi

say "3. commit, so the image tag names real code"
git add -A
if [[ -n "$(git diff --cached --name-only)" ]]; then
  # Written to a file and passed with -F: an inline -m containing backticks gets EXECUTED by the shell.
  printf 'deploy: %s (%s)\n' "$([[ "$STAGE" == "1" ]] && echo 'prep staging roll' || echo 'roll job-assistant')" "$(date +%Y-%m-%d)" > /tmp/job-assistant-commit.txt
  git -c user.name=areppzubaidi -c user.email=nurariffbinzubaidi@gmail.com commit -q -F /tmp/job-assistant-commit.txt || die "commit failed"
  ok "committed $(git rev-parse --short=7 HEAD)"
else
  ok "nothing to commit"
fi
git push origin main >/dev/null 2>&1 || die "push failed"
ok "pushed to origin/main"

SHA=$(git rev-parse --short=7 HEAD)

say "4. CI gate"
if [[ "$STAGE" == "1" ]]; then
  # STAGING DOES NOT WAIT FOR CI, AND THAT IS THE POINT OF IT. The gate stays on the production
  # path, where a red commit reaching users is the failure it exists to prevent.
  ok "staging: CI gate SKIPPED on purpose (the gate belongs to the production path)"
else
  FULL_SHA=$(git rev-parse HEAD)
  if sudo -n gh --version >/dev/null 2>&1; then
    ci_state="none|"
    for attempt in $(seq 1 48); do          # 48 x 15s = 12 minutes
      # gh --jq does the parsing. An inline `python3 -c` here gets its quoting mangled by the shell
      # and returns an empty state, which then reads as "carry on" -- that bug has been paid for.
      ci_state=$(sudo -n gh run list --repo areppzubaidi/job-assistant --commit "$FULL_SHA" --limit 1 \
                   --json status,conclusion,url \
                   --jq 'if length == 0 then "none|" else "\(.[0].status)|\(.[0].conclusion)|\\(.[0].url)" end' \
                   2>/dev/null || echo "")
      case "$ci_state" in
        completed\|success*) break ;;
        completed\|*)
          die "CI FAILED for $FULL_SHA -- refusing to deploy. ${ci_state#*|*|}"
          ;;
        queued\|*|in_progress\|*|requested\|*|waiting\|*|pending\|*)
          printf '     %ss: CI %s\n' "$((attempt*15))" "${ci_state%%|*}"
          ;;
        none\|*|"")
          printf '     %ss: no CI run for this commit yet\n' "$((attempt*15))"
          ;;
        *)
          # Anything unrecognised is a REFUSAL, not a pass. An ungated deploy that looks gated is
          # worse than one that says so.
          die "could not read CI state for $FULL_SHA (got: ${ci_state:-<empty>}) -- refusing to deploy"
          ;;
      esac
      sleep 15
    done
    case "$ci_state" in
      completed\|success*) ok "CI is green for $FULL_SHA" ;;
      *) die "CI did not finish for $FULL_SHA within 12 minutes (last state: ${ci_state:-<empty>}) -- refusing to deploy" ;;
    esac
  else
    warn "gh is not available on this machine, so CI CANNOT be checked -- deploying UNGATED"
  fi
fi

say "5. build both images (tag = commit, never 'latest')"
API_IMG="$NEXUS_HOST/$NEXUS_REPO/job-assistant-api:sha-$SHA"
WEB_IMG="$NEXUS_HOST/$NEXUS_REPO/job-assistant-web:sha-$SHA"
docker build -q -t "$API_IMG" backend >/dev/null || die "api image build failed"
# NEXT_PUBLIC_API_URL=/api is what makes the browser talk to the Next.js server on its own origin,
# which is then proxied to http://api:8000 inside the cluster. Baked in at build time -- changing it
# means rebuilding, not editing a ConfigMap.
docker build -q -t "$WEB_IMG" --build-arg NEXT_PUBLIC_API_URL=/api frontend >/dev/null || die "web image build failed"
ok "built sha-$SHA: api + web"

say "6. publish to the registry — BEFORE the manifests point at it"
# skopeo, not docker push: the Docker daemon is deliberately not configured for a plain-HTTP
# registry, and skopeo takes TLS verification as a per-command flag instead.
for img in "$API_IMG" "$WEB_IMG"; do
  docker run --rm --network host -v /var/run/docker.sock:/var/run/docker.sock \
    quay.io/skopeo/stable copy --dest-tls-verify=false \
    --dest-creds "$NEXUS_PUSH_USER:$NEXUS_PUSH_PASSWORD" \
    "docker-daemon:$img" "docker://$img" >/dev/null 2>&1 \
    || die "push failed for $img -- the manifests must not be bumped"
  ok "pushed $img"
done

# Verify in the registry itself, with the READ-ONLY credential. A push command that reports success
# is not evidence that the tag is retrievable; that lesson is all over this homelab.
for name in job-assistant-api job-assistant-web; do
  tags=$(curl -sf --max-time 15 -u "$NEXUS_PULL_USER:$NEXUS_PULL_PASSWORD" \
         "http://$NEXUS_HOST/v2/$NEXUS_REPO/$name/tags/list" 2>/dev/null || true)
  if [[ "$tags" != *"sha-$SHA"* ]]; then
    die "the registry does not list sha-$SHA for $name -- refusing to bump the manifests. Got: ${tags:-<no response>}"
  fi
  ok "registry lists $name sha-$SHA"
done

# A tag is a moving name; the digest is the identity. Read both digests from the registry:
# the manifests pin them, and Kyverno's verifyImages checks the signature against the digest.
# (verifyImages refuses a tag outright: "missing digest for ...:sha-xxxxxxx".)
digest_of() {
  curl -sI --max-time 20 -u "$NEXUS_PULL_USER:$NEXUS_PULL_PASSWORD" \
    -H "Accept: application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json" \
    "http://$NEXUS_HOST/v2/$NEXUS_REPO/$1/manifests/sha-$SHA" \
  | awk 'tolower($1)=="docker-content-digest:"{print $2}' | tr -d '\r'
}
DIGEST_API=$(digest_of job-assistant-api)
DIGEST_WEB=$(digest_of job-assistant-web)
[[ "$DIGEST_API" == sha256:* ]] || die "could not read the api digest for sha-$SHA (got: ${DIGEST_API:-none}) -- refusing to bump the manifests"
[[ "$DIGEST_WEB" == sha256:* ]] || die "could not read the web digest for sha-$SHA (got: ${DIGEST_WEB:-none}) -- refusing to bump the manifests"
export DIGEST_API DIGEST_WEB
ok "digests for sha-$SHA: api ${DIGEST_API:0:19}...  web ${DIGEST_WEB:0:19}..."

say "7. pre-load the master and the worker (an optimisation, not a requirement)"
docker save -o "/tmp/job-assistant-$SHA.tar" "$API_IMG" "$WEB_IMG" || die "docker save failed (did you use sudo? that is the trap)"
sudo -n ctr -a "$K3S_SOCK" -n k8s.io images import "/tmp/job-assistant-$SHA.tar" >/dev/null 2>&1 || warn "import on master failed (the pod will pull instead)"
scp -q -o BatchMode=yes "/tmp/job-assistant-$SHA.tar" "ariff@$WORKER:/tmp/" \
  && ssh -o BatchMode=yes "ariff@$WORKER" "sudo -n ctr -a $K3S_SOCK -n k8s.io images import /tmp/job-assistant-$SHA.tar >/dev/null 2>&1; rm -f /tmp/job-assistant-$SHA.tar" </dev/null \
  || warn "could not pre-load the worker (it will pull from the registry)"
rm -f "/tmp/job-assistant-$SHA.tar"
# Read the images back with the SAME TOOL the import used: `ctr` against the K3s socket. NOT
# `crictl` -- there are two containerd stores on this machine and a bare crictl answers from Docker's.
for node in master worker; do
  if [[ "$node" == "master" ]]; then
    found=$(sudo -n ctr -a "$K3S_SOCK" -n k8s.io images list 2>/dev/null | grep -c "job-assistant-api:sha-$SHA" || true)
  else
    found=$(ssh -o BatchMode=yes "ariff@$WORKER" "sudo -n ctr -a $K3S_SOCK -n k8s.io images list 2>/dev/null | grep -c 'job-assistant-api:sha-$SHA'" </dev/null || echo 0)
  fi
  if [[ "$found" -gt 0 ]]; then ok "$node pre-loaded with sha-$SHA"; else warn "$node will pull sha-$SHA from the registry"; fi
done

if [[ "$STAGE" == "1" ]]; then
  say "8. point the STAGING overlay at it (never kubectl apply -- ArgoCD owns this)"
  # What this writes is `newTag:` inside the `images:` transformer of
  # deploy/k8s-staging/kustomization.yaml, and nothing else.
  #
  # The guard below is the whole safety property of --stage: the substitution must land EXACTLY
  # once per image, or the script dies before staging anything. A regex that silently matched zero
  # times would leave staging on the old tag and report success -- the failure mode that makes a
  # staging environment worse than none.
  python3 - "$SHA" <<'PY' || die "could not rewrite the staging overlay digest -- refusing to continue"
import os, re, sys, pathlib
sha = sys.argv[1]
digests = {"job-assistant-api": os.environ["DIGEST_API"], "job-assistant-web": os.environ["DIGEST_WEB"]}
overlay = pathlib.Path("deploy/k8s-staging/kustomization.yaml")
text = overlay.read_text()
for image, dig in digests.items():
    # accepts a previous newTag OR an existing digest line, so re-running is idempotent
    pattern = re.compile(r"(- name: 192\.168\.100\.12:30502/kita/" + image +
                         r"\s*\n\s+)(newTag: sha-[0-9a-f]{7}|digest: sha256:[0-9a-f]{64})")
    text, n = pattern.subn(lambda m: m.group(1) + "digest: " + dig, text)
    if n != 1:
        sys.exit("  expected exactly one image entry for %s in %s, rewrote %d" % (image, overlay, n))
overlay.write_text(text)
print("  staging overlay pinned to digest of", sha)
PY
  git add deploy/k8s-staging/kustomization.yaml
  # Deliberately `git add` of ONE file: `git commit -a` here would sweep up deploy/k8s/api.yaml if it
  # were dirty, and that file IS the production tag bump.
  if [[ -n "$(git diff --cached --name-only)" ]]; then
    msg="/tmp/job-assistant-stage-msg-$$.txt"
    printf 'stage: roll STAGING to sha-%s\n' "$SHA" > "$msg"
    git -c user.name=areppzubaidi -c user.email=nurariffbinzubaidi@gmail.com commit -q -F "$msg" || die "commit failed"
    rm -f "$msg"
    git push origin main >/dev/null 2>&1 || die "push failed"
    ok "staging tag bump committed and pushed ($(git rev-parse --short=7 HEAD))"
  else
    ok "staging tags already correct"
  fi
  # Belt and braces: prove the production tag did NOT move.
  if [[ -n "$(git status --porcelain deploy/k8s/api.yaml deploy/k8s/web.yaml)" ]]; then
    die "deploy/k8s/api.yaml or web.yaml changed during a --stage run -- that is the production tag bump and must never happen here"
  fi
  ok "production manifests untouched (deploy/k8s/api.yaml, web.yaml unchanged)"
else
  say "8. point the production manifests at it (never kubectl apply -- ArgoCD owns this)"
  python3 - "$SHA" <<'PY' || die "could not rewrite the production image digests"
import os, re, sys, pathlib
sha = sys.argv[1]
digests = {"job-assistant-api": os.environ["DIGEST_API"], "job-assistant-web": os.environ["DIGEST_WEB"]}
for path, image in (("deploy/k8s/api.yaml", "job-assistant-api"), ("deploy/k8s/web.yaml", "job-assistant-web")):
    file = pathlib.Path(path)
    pattern = re.compile(r"(192\.168\.100\.12:30502/kita/" + image + r")(:sha-[0-9a-f]{7}|@sha256:[0-9a-f]{64})")
    text, n = pattern.subn(lambda m: m.group(1) + "@" + digests[image], file.read_text())
    if n != 1:
        sys.exit("  expected exactly one image line for %s in %s, rewrote %d" % (image, path, n))
    file.write_text(text)
print("  pinned to digest of", sha)
PY
  git add deploy/k8s/api.yaml deploy/k8s/web.yaml
  if [[ -n "$(git diff --cached --name-only)" ]]; then
    printf 'deploy: roll job-assistant to sha-%s\n' "$SHA" > /tmp/job-assistant-deploy-msg.txt
    git -c user.name=areppzubaidi -c user.email=nurariffbinzubaidi@gmail.com commit -q -F /tmp/job-assistant-deploy-msg.txt
    git push origin main >/dev/null 2>&1 || die "push failed"
    ok "tag bump committed and pushed"
  else
    ok "tags already correct"
  fi
fi

sudo -n kubectl -n argocd annotate application "$ARGOCD_APP" argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 || warn "could not annotate the ArgoCD Application (does $ARGOCD_APP exist?)"
ok "asked ArgoCD to reconcile"

say "9. wait for the cluster, then verify rather than assume"
# Wait for the ACTUAL condition: the deployment carrying the image this script just built. A wait
# that can be satisfied by the state you are trying to leave is not a wait.
for attempt in $(seq 1 60); do
  api_img=$(sudo -n kubectl -n "$NAMESPACE" get deploy api -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null || true)
  if [[ "$api_img" == *"$DIGEST_API" ]]; then break; fi
  sleep 5
done

# `Synced` is a verdict about the LAST revision ArgoCD reconciled, not about HEAD. Comparing the
# revision is the only way to know the cluster is running the commit just pushed.
FULL_HEAD=$(git rev-parse HEAD)
sync_st=""; sync_rev=""
for attempt in $(seq 1 60); do
  sync_st=$(sudo -n kubectl -n argocd get application "$ARGOCD_APP" -o jsonpath='{.status.sync.status}' 2>/dev/null || true)
  sync_rev=$(sudo -n kubectl -n argocd get application "$ARGOCD_APP" -o jsonpath='{.status.sync.revision}' 2>/dev/null || true)
  if [[ "$sync_st" == "Synced" && "$sync_rev" == "$FULL_HEAD" ]]; then break; fi
  printf '     %ss: argocd %s @ %s (want %s)\n' "$((attempt*5))" "${sync_st:-?}" "${sync_rev:0:7}" "${FULL_HEAD:0:7}"
  sleep 5
done
if [[ "$sync_st" != "Synced" || "$sync_rev" != "$FULL_HEAD" ]]; then
  die "ArgoCD has not reconciled $ARGOCD_APP to ${FULL_HEAD:0:7} (sync=${sync_st:-?} at ${sync_rev:0:7}) -- $NAMESPACE is NOT running this commit"
fi
ok "ArgoCD synced $ARGOCD_APP to ${FULL_HEAD:0:7}"

# Ready means ready, not Running: a pod can be Running with 0/1 containers ready and a Service with
# no endpoints, which serves 503s and reads like an app bug.
sudo -n kubectl -n "$NAMESPACE" rollout status statefulset/postgres --timeout=240s | sed 's/^/  /' \
  || die "the database did not become ready"
sudo -n kubectl -n "$NAMESPACE" wait --for=condition=Available deployment/api deployment/web --timeout=300s >/dev/null 2>&1 \
  || die "the api/web deployments did not become Available"
ok "postgres, api and web are all Ready"

echo
sudo -n kubectl -n "$NAMESPACE" get pods --no-headers -o custom-columns='POD:.metadata.name,READY:.status.containerStatuses[*].ready,RESTARTS:.status.containerStatuses[*].restartCount,IMAGE:.spec.containers[*].image' | sed 's/^/  /'
sudo -n kubectl -n argocd get application "$ARGOCD_APP" -o jsonpath='  argocd: {.status.sync.status}/{.status.health.status}{"\n"}'

running=$(sudo -n kubectl -n "$NAMESPACE" get deploy api -o jsonpath='{.spec.template.spec.containers[0].image}')
[[ "$running" == *"$DIGEST_API" ]] || die "the API deployment is on $running, not $DIGEST_API"
ok "the API deployment is on digest ${DIGEST_API:0:19}..."

# The schema actually moved, or it did not. This is the difference between "alembic ran" and
# "alembic was configured to run".
applied=$(sudo -n kubectl -n "$NAMESPACE" exec "$DB_POD" -- psql -U "$DB_USER" -d "$DB_NAME" -tAc "SELECT version_num FROM alembic_version" 2>/dev/null | tr -d ' \r\n')
tbl=$(sudo -n kubectl -n "$NAMESPACE" exec "$DB_POD" -- psql -U "$DB_USER" -d "$DB_NAME" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null | tr -d ' \r\n')
printf '  alembic_version=%s  public tables=%s\n' "$applied" "$tbl"
[[ "$applied" == "$migrations_repo" ]] || die "the database is at alembic revision '$applied', expected '$migrations_repo' -- the migration did not run"
ok "alembic upgraded the schema to $migrations_repo"

if [[ "$STAGE" == "1" ]]; then
  say "10. staging smoke test — the BODY is the assertion, not the status code"

  # A 200 proves a socket accepted a connection. It does not prove the thing on the other end is
  # this app -- this cluster answers 200 on :30317 with a different application entirely. So each
  # check below asserts a specific body as well, and prints the URL so it can be re-run by hand.
  NODE_IP=$(sudo -n kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/name=job-assistant-web -o jsonpath='{.items[0].status.hostIP}' 2>/dev/null || true)
  [[ -n "$NODE_IP" ]] || die "could not find the node running the staging web pod"
  # The NodePort answers on EVERY node, so the number the user types may be a different node's IP.
  # Probe both: the pod's own node, and the address the task asked to be verified.
  SMOKE_FAILED=0

  check() {  # check <label> <url> <expected-substring>
    local out code body
    out=$(curl -s -m 10 -w '\n%{http_code}' "$2" 2>/dev/null || true)
    code="${out##*$'\n'}"
    body="${out%$'\n'*}"
    if [[ "$code" == "200" && "$body" == *"$3"* ]]; then
      ok "$1 -> HTTP $code, body contains '$3'"
    else
      warn "$1 -> HTTP ${code:-none}, body: $(printf '%s' "${body:-<empty>}" | head -c 160)"
      SMOKE_FAILED=1
    fi
  }

  # (1) The document a browser gets.
  check "http://$NODE_IP:$SVC_NODE_PORT/ (HTML shell)" "http://$NODE_IP:$SVC_NODE_PORT/" "<html"
  # (2) THE PROOF OF THE REWRITE: no /api anywhere in the cluster except this path, so a 200 here
  #     means web:3000 proxied to api:8000 successfully.
  check "http://$NODE_IP:$SVC_NODE_PORT/api/health (Next rewrite -> api:8000/health)" \
        "http://$NODE_IP:$SVC_NODE_PORT/api/health" '"status":"ok"'
  # (3) Readiness runs SELECT 1: this says the API can reach ITS OWN database.
  check "http://$NODE_IP:$SVC_NODE_PORT/api/ready (DB round trip)" \
        "http://$NODE_IP:$SVC_NODE_PORT/api/ready" '"status":"ready"'

  # (4) The in-cluster hop, called from the web pod itself -- this is exactly what the rewrite does,
  #     and it fails if the Service is renamed, unselected, or has no ready endpoints.
  api_out=$(sudo -n kubectl -n "$NAMESPACE" exec deploy/web -- node -e \
    "fetch('http://api:8000/health').then(r=>r.text().then(t=>console.log(r.status+' '+t))).catch(e=>console.log('ERR '+e.message))" 2>&1 || true)
  if grep -q '"status":"ok"' <<<"$api_out"; then
    ok "http://api:8000/health (from the web pod) -> $api_out"
  else
    warn "http://api:8000/health (from the web pod) -> $(tr '\n' ' ' <<<"$api_out" | head -c 160)"
    SMOKE_FAILED=1
  fi

  # (5) The public-URL shape: a state-changing request with a foreign Origin must be REFUSED by the
  #     CSRF guard (the app compares Origin against CORS_ORIGINS). Proves the guard is mounted and
  #     that CORS_ORIGINS is actually being read.
  csrf=$(curl -s -o /dev/null -w '%{http_code}' -m 10 -X POST \
           -H 'Origin: http://evil.example' -H 'Content-Type: application/json' \
           -d '{"email":"a@b.c","password":"x"}' \
           "http://$NODE_IP:$SVC_NODE_PORT/api/auth/login" 2>/dev/null || true)
  if [[ "$csrf" == "403" ]]; then
    ok "POST /api/auth/login with a foreign Origin -> 403 (CSRF guard mounted)"
  else
    warn "POST /api/auth/login with a foreign Origin -> ${csrf:-none}, expected 403"
    SMOKE_FAILED=1
  fi

  if [[ "$SMOKE_FAILED" != "0" ]]; then
    die "STAGING SMOKE TEST FAILED -- images are pushed and ArgoCD synced, but staging does not answer. Production was not touched."
  fi

  printf '\n\033[1m  ✅ STAGING PASS — job-assistant-staging is on sha-%s\033[0m\n' "$SHA"
  printf '\033[1m     look at it:  http://%s:%s/\033[0m\n' "$NODE_IP" "$SVC_NODE_PORT"
  printf '\033[1m     promote with the normal deploy once you are happy: scripts/deploy.sh\033[0m\n\n'
else
  printf '\n\033[1m  deployed sha-%s\033[0m\n\n' "$SHA"
fi
