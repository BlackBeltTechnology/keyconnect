#!/bin/sh
# Operator restore check (release-deployment "Operator restore check"):
#   restore-check.sh <backup-dir> <age-identity-file> <setup.toml>
# Restores the newest complete dump set (litellm, keyconnect, keycloak) into a throwaway copy of the setup's
# data and application services: its own compose project and volumes, an internal network (no egress), no edge and
# no backup service. Waits for every service to be healthy, checks keyconnect-api /healthz, reports PASS or FAIL
# and removes the throwaway copy. The running deployment is not touched. Also the monthly CI restore drill.
# The throwaway copy is the setup's own compose configuration (`deploy.sh` exports it), so images, settings and
# secrets are exactly those of the deployment; only the project name and the network change.
set -eu
[ $# -eq 3 ] || { echo "usage: $0 <backup-dir> <age-identity-file> <setup.toml>" >&2; exit 2; }
dir=$(cd "$1" && pwd)
identity=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
setup=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
here=$(cd "$(dirname "$0")" && pwd)
P=keyconnect-restorecheck
work=$(mktemp -d)
fail() { echo "restore-check: FAIL: $1" >&2; exit 1; }
dc() { docker compose -p "$P" -f "$work/stack.yaml" "$@"; }
cleanup() {
  [ -f "$work/stack.yaml" ] && dc down -v --remove-orphans > /dev/null 2>&1
  rm -rf "$work"
}
trap cleanup EXIT INT TERM

ts=$(ls "$dir" | sed -nE 's/^(litellm|keyconnect|keycloak)-([0-9]{8}T[0-9]{6}Z)\.dump\.age$/\2/p' | sort | uniq -c \
  | awk '$1 == 3 { t = $2 } END { print t }')
[ -n "$ts" ] || fail "no complete dump set in $dir"

# the setup's resolved compose configuration, every module (deploy.sh exports it without starting anything)
"$here/deploy.sh" export "$setup" "$work/modules" > /dev/null || fail "cannot read the setup $setup"
"${KEYCONNECT_PYTHON:-python3}" "$here/deploy/restore_stack.py" "$work/modules" "$work/stack.yaml" || exit 1

echo "restore-check: restoring dump set $ts into project $P"
dc up -d --wait postgres > /dev/null 2>&1 || fail "throwaway postgres did not start"
for db in litellm keyconnect keycloak; do
  dc run --rm --no-deps -T -v "$dir:/restore:ro" -v "$identity:/identity:ro" --entrypoint sh restore -c \
    "set -o pipefail; age -d -i /identity /restore/$db-$ts.dump.age | pg_restore -h postgres -U postgres -d $db --clean --if-exists --exit-on-error" \
    || fail "$db did not decrypt or restore (wrong key or damaged dump)"
done
if ! dc up -d --wait --wait-timeout "${RESTORE_CHECK_TIMEOUT:-600}" litellm keyconnect-api keycloak redis redis-kc > /dev/null; then
  dc ps -a --format '{{.Service}}: {{.Status}}' >&2
  for svc in $(dc ps -a --format '{{.Service}} {{.State}} {{.Health}}' | awk '$2 != "running" || $3 == "unhealthy" { print $1 }'); do
    echo "--- $svc (last lines)" >&2
    dc logs --no-color --tail 30 "$svc" >&2 2>&1 || true
  done
  fail "the restored stack did not become healthy"
fi
dc exec -T keyconnect-api /venv/bin/python -c \
  "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz').status != 200)" \
  || fail "keyconnect-api /healthz"
echo "restore-check: PASS ($ts)"
