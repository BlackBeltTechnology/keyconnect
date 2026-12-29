#!/usr/bin/env bash
# easy-first-sign-in 2.3: a new person on Linux, for real. Builds the .deb and AppImage in Ubuntu 24.04, offers them on
# test stack slot N (https://kc.localhost:<port>, Caddy's internal CA), then, once per format in a fresh container
# (Xvfb, openbox, D-Bus, gnome-keyring, Chromium): sign in on the website, download from the Desktop app page, check,
# install, start, one click on "Sign in", "Connected"; token in the keyring, no panic, second start signed in.
# Usage: client/scripts/linux-first-run.sh <slot> [deb|AppImage ...]     (default both)
#   KC_REBUILD=1  build the bundles again     KC_KEEP=1  leave the stack up     LOOK=ubuntu:GNOME  XDG_CURRENT_DESKTOP
# Screenshots: .scratch/shots. The stack goes down at the end, also after a failure.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
slot=${1:?usage: linux-first-run.sh <slot> [deb|AppImage ...]}
shift
[ $# -gt 0 ] || set -- deb AppImage
dir=client/scripts/linux-first-run
out=$root/.scratch/linux-first-run
shots=$root/.scratch/shots
version=$(node -p "require('./client/package.json').version")
case $(docker info --format '{{.Architecture}}') in aarch64 | arm64) arch=arm64 ;; *) arch=x64 ;; esac
mkdir -p "$out" "$shots"

if [ -n "${KC_REBUILD:-}" ] || ! ls "$out"/*.deb > /dev/null 2>&1; then
  docker build -q -t kc-first-run-build --target build "$dir" > /dev/null
  rm -f "$out"/*
  docker run --rm --name kc-first-run-build -e APPIMAGE_EXTRACT_AND_RUN=1 -e CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-4}" \
    -e KC_OPENAPI_JSON=/src/server/api/openapi.json -e CARGO_TARGET_DIR=/target \
    -v "$root":/src:ro -v kc-first-run-target:/target -v kc-first-run-registry:/root/.cargo/registry -v "$out":/out \
    kc-first-run-build bash -euc "
      mkdir -p /work && tar -C /src -c --exclude=node_modules --exclude=target --exclude=test-results client | tar -C /work -x
      rm -rf /target/release/bundle && cd /work/client && tauri build --bundles deb,appimage
      /src/.github/scripts/collect-bundle.sh /target/release/bundle linux $arch $version /out"
fi
docker build -q -t kc-first-run-desktop --target desktop "$dir" > /dev/null
(cd "$out" && rm -f SHA256SUMS && shasum -a 256 -- *"$version"* > SHA256SUMS)

export KC_STACK_TLS=1 KEYCONNECT_VERSION=$version KC_EXTRA_PROFILE=none
stack() { ops/test-stack.sh "$slot" "$@"; }
eval "$(ops/test-stack.sh env "$slot")"
[ -n "${KC_KEEP:-}" ] || trap 'stack down -v > /dev/null 2>&1' EXIT
if ! docker ps --format '{{.Names}}' | grep -q "^$COMPOSE_PROJECT_NAME-proxy-1$"; then stack up; fi
stack cp "$out/." "keyconnect-api:/tmp/installers" > /dev/null
stack exec -T -u 0 keyconnect-api sh -c "mkdir -p /downloads/$version && cp /tmp/installers/* /downloads/$version/" \
  || stack run --rm --no-deps -T -v "$out:/new:ro" installers-init sh -c "mkdir -p /downloads/$version && cp /new/* /downloads/$version/"

# Ana's account: Keycloak admin REST on the test-only port, home group through the membership job.
pw=$(sed -n 's/^KC_BOOTSTRAP_ADMIN_PASSWORD=//p' ops/.env)
export KC_USER="ana-$RANDOM" KC_PASSWORD="ana-first-run-password"
field() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
token=$(curl -fsS "$KC_KEYCLOAK_ADMIN_URL/realms/master/protocol/openid-connect/token" -d grant_type=password -d client_id=admin-cli \
  -d username=bootstrap-admin --data-urlencode "password=$pw" | field '["access_token"]')
kc() { curl -fsS -H "Authorization: Bearer $token" -H "Content-Type: application/json" "$KC_KEYCLOAK_ADMIN_URL/admin/realms/keyconnect$1" "${@:2}"; }
kc /users -d "{\"username\":\"$KC_USER\",\"email\":\"$KC_USER@example.com\",\"firstName\":\"Ana\",\"lastName\":\"Lima\",\"enabled\":true,\"emailVerified\":true,\"credentials\":[{\"type\":\"password\",\"value\":\"$KC_PASSWORD\",\"temporary\":false}]}"
uid=$(kc "/users?exact=true&username=$KC_USER" | field '[0]["id"]')
membership() { stack exec -T keyconnect-api /venv/bin/python -m keyconnect_api.jobs membership "$@" | tail -1; }
membership user "$uid" --name "Ana Lima" --email "$KC_USER@example.com" > /dev/null
membership home "$uid" "$(membership group-ensure platform | field '["group"]')" > /dev/null

code=0
for format in "$@"; do
  echo "== $format"
  docker run --rm --name "kc-first-run-$slot" --add-host host.docker.internal:host-gateway --shm-size 1g \
    --device /dev/fuse --cap-add SYS_ADMIN --security-opt apparmor=unconfined \
    -e ORIGIN="https://kc.localhost:$KEYCONNECT_HTTP_PORT" -e PORT="$KEYCONNECT_HTTP_PORT" -e VERSION="$version" -e KC_USER -e KC_PASSWORD \
    -e LOOK="${LOOK:-ubuntu:GNOME}" -v "$root/$dir":/scripts:ro -v "$KC_STACK_COMPOSE_DIR.crt":/ca.crt:ro -v "$shots":/shots \
    kc-first-run-desktop /scripts/inside.sh "$format" || code=1
done
[ "$code" = 0 ] && echo "linux-first-run: ok" || echo "linux-first-run: FAIL"
exit "$code"
