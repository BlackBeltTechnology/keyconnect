#!/bin/sh
# Operator restore check (release-deployment "Operator restore check"):
#   ops/restore-check.sh <backup-dir> <age-identity-file>
# Restores the newest complete dump set (litellm, keyconnect, keycloak) into a throwaway stack (own compose project,
# own volumes, no egress, no proxy, no backup service), waits for every service to be healthy, checks keyconnect-api
# /healthz, reports PASS or FAIL and removes the throwaway stack. The running stack is not touched.
# Also the monthly CI restore drill (.github/workflows/restore-drill.yml).
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <backup-dir> <age-identity-file>" >&2; exit 2; }
dir=$(cd "$1" && pwd)
identity=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
cd "$(dirname "$0")"
env_get() { sed -n "s/^$1=//p" .env 2> /dev/null | tail -1; }
files=${COMPOSE_FILE:-$(env_get COMPOSE_FILE)}
COMPOSE_FILE="${files:-compose.yaml}:compose.restore-check.yaml"
export COMPOSE_FILE
P=keyconnect-restorecheck
dc() { docker compose -p "$P" "$@"; }
fail() { echo "restore-check: FAIL: $1" >&2; exit 1; }
cleanup() { dc down -v --remove-orphans > /dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM

ts=$(ls "$dir" | sed -nE 's/^(litellm|keyconnect|keycloak)-([0-9]{8}T[0-9]{6}Z)\.dump\.age$/\2/p' | sort | uniq -c \
  | awk '$1 == 3 { t = $2 } END { print t }')
[ -n "$ts" ] || fail "no complete dump set in $dir"
echo "restore-check: restoring dump set $ts into project $P"
cleanup
dc up -d --wait postgres > /dev/null 2>&1 || fail "throwaway postgres did not start"
for db in litellm keyconnect keycloak; do
  dc run --rm --no-deps -T -v "$dir:/restore:ro" -v "$identity:/identity:ro" --entrypoint sh backup -c \
    "set -o pipefail; age -d -i /identity /restore/$db-$ts.dump.age | pg_restore -h postgres -U postgres -d $db --clean --if-exists --exit-on-error" \
    || fail "$db did not decrypt or restore (wrong key or damaged dump)"
done
dc up -d --wait --wait-timeout "${RESTORE_CHECK_TIMEOUT:-600}" litellm keyconnect-api keycloak redis redis-kc > /dev/null \
  || fail "the restored stack did not become healthy"
dc exec -T keyconnect-api /venv/bin/python -c \
  "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz').status != 200)" \
  || fail "keyconnect-api /healthz"
echo "restore-check: PASS ($ts)"
