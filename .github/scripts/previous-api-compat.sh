#!/usr/bin/env bash
# Expand/contract check (13.18, E498): run keyconnect-api of the previous release on the schema this build migrated,
# then the smoke suite. Fails when the previous api is not healthy or a smoke test fails (a contract step that shipped
# too early, e.g. a dropped column the previous release reads). This build's api is restored on exit.
# usage: previous-api-compat.sh <previous api image> <previous version> [pytest paths...]
# A previous version below .github/rollback-floor is not started: that release declares "restore the backup".
# Without a declared floor the script fails.
# Needs the CI/test stack up (`ops/test-stack.sh N up`; COMPOSE_PROJECT_NAME of the slot, default slot 0).
set -euo pipefail

image=${1:?previous api image} version=${2:?previous version}
shift 2
[ $# -gt 0 ] || set -- tests/integration/test_stack_smoke.py tests/conformance/test_smoke.py
root=$(cd "$(dirname "$0")/../.." && pwd)
floor=$(sed -e 's/#.*//' "$root/.github/rollback-floor" 2>/dev/null | tr -d '[:space:]') || floor=
if ! [[ $floor =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "no minimum rollback version declared in .github/rollback-floor (one line X.Y.Z)" >&2
  exit 1
fi
if [ "$version" != "$floor" ] && [ "$(printf '%s\n%s\n' "$version" "$floor" | sort -V | head -n1)" = "$version" ]; then
  echo "::notice::keyconnect-api $version is older than the minimum rollback version $floor: restore the backup to roll back"
  exit 0
fi
slot=${COMPOSE_PROJECT_NAME:-keyconnect-s0}; slot=${slot##*-s}
compose=("$root/ops/test-stack.sh" "$slot")
overlay=$(mktemp "${TMPDIR:-/tmp}/kc-previous-api.XXXXXX")

restore() {
  rc=$?
  rm -f "$overlay"
  echo "restoring this build's keyconnect-api"
  "${compose[@]}" up -d --wait --wait-timeout 180 --no-deps --no-build keyconnect-api || rc=1
  exit "$rc"
}
trap restore EXIT

cat > "$overlay" <<EOF
services:
  keyconnect-api:
    image: $image
    pull_policy: missing
    environment:
      KEYCONNECT_VERSION: "$version"
EOF

# migrate already ran with this build (--no-deps): the previous release must not touch the schema
if ! "${compose[@]}" -f "$overlay" up -d --wait --wait-timeout 120 --no-deps --no-build keyconnect-api; then
  echo "keyconnect-api $version did not become healthy on this schema" >&2
  "${compose[@]}" logs --no-color --tail 60 keyconnect-api >&2 || true
  exit 1
fi
echo "keyconnect-api $version healthy"
cd "$root"
KC_STACK_UP=1 uv run pytest -p no:cacheprovider "$@"
