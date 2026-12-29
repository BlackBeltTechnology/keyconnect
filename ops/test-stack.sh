#!/bin/sh
# Run a test stack in slot N (0 = default ports) so several stacks can run side by side. The stack is the `test`
# example (docs/deploy/examples/test), deployed with deploy.sh like any setup (modular-server-deployment 6.4).
# Usage: eval "$(ops/test-stack.sh env 2)"; ops/test-stack.sh 2 up --build
#   N up [--build] [-d] [--wait]   build the images if asked or missing, then `deploy.sh up` (ends with verify)
#   N up <flags> <service...>      compose `up` of single services of the running stack (e.g. api-b)
#   N web                          build server/web here and put it into the running slot (seconds, no image, no restart)
#   N api                          rebuild the api image and restart only both keyconnect-api
#   N down [-v]                    compose down of the slot and its overlays, `deploy.sh down`; -v also the volumes
#   N restore-check <dir> <identity>  ops/restore-check.sh with the slot's setup
#   N deploy <command>             deploy.sh <command> on the slot's setup (upgrade, verify, status, ...)
#   N <compose args...>            any other compose command on the running stack (logs, ps, exec, stop, ...)
# Slot N: project keyconnect-sN, every published port + 10*N, own image tag sN so slots can build different code
# side by side. KC_OVERLAY="<file> [<file>...]" (e.g. tests/integration/accounts_compose.yaml): L2 overlays applied over the
# deployed slot by `up` (compose, after deploy.sh) and by every later compose command of this script. Secrets: ops/.env. api-b (second keyconnect-api) runs too; KC_EXTRA_PROFILE=none leaves it out.
set -eu
cd "$(dirname "$0")/.."
root=$(pwd)
if [ "$1" = env ]; then
  n=$2; o=$((n * 10))
  echo "export COMPOSE_PROJECT_NAME=keyconnect-s$n KEYCONNECT_HTTP_PORT=$((8480 + o)) KC_BASE_URL=http://localhost:$((8480 + o)) KC_PORT_LITELLM_A=$((14000 + o)) KC_PORT_LITELLM_B=$((14001 + o)) KC_PORT_API=$((18000 + o)) KC_PORT_API_B=$((18001 + o)) KC_PORT_REDIS_KC=$((16379 + o)) KC_PORT_KEYCLOAK=$((18081 + o)) KC_PORT_FAKE=$((19000 + o)) KC_KEYCLOAK_ADMIN_URL=http://127.0.0.1:$((18081 + o))/auth KC_IMAGE_TAG=s$n KC_STACK_COMPOSE_DIR=$root/.kc-stack/keyconnect-s$n"
  exit 0
fi
n=$1; shift
# secrets: ops/.env (ops/dev-env.sh writes it) into the environment, which deploy.sh reads; then the slot
set -a
. ops/.env
set +a
eval "$(sh "$0" env "$n")"
setup=docs/deploy/examples/test/setup.toml
export KEYCONNECT_COMPOSE_PROJECT="$COMPOSE_PROJECT_NAME" KEYCONNECT_IMAGE_TAG="$KC_IMAGE_TAG" \
  KEYCONNECT_PUBLIC_URL="http://localhost:$KEYCONNECT_HTTP_PORT" KEYCONNECT_EDGE_BIND_HTTP="127.0.0.1:$KEYCONNECT_HTTP_PORT" \
  KEYCONNECT_COMPOSE_EXPORT="$KC_STACK_COMPOSE_DIR"
# KC_STACK_TLS=1: the slot answers https://kc.localhost:<its port> (Caddy's internal CA, copied to
# .kc-stack/keyconnect-sN.crt); the desktop app takes https servers only (client/scripts/linux-first-run.sh)
if [ "${KC_STACK_TLS:-}" = 1 ]; then
  mkdir -p "$(dirname "$KC_STACK_COMPOSE_DIR")"
  export KEYCONNECT_TLS=internal KEYCONNECT_PUBLIC_URL="https://kc.localhost:$KEYCONNECT_HTTP_PORT" \
    KEYCONNECT_EDGE_BIND_HTTP="" KEYCONNECT_EDGE_BIND_HTTPS="127.0.0.1:$KEYCONNECT_HTTP_PORT" \
    KEYCONNECT_VERIFY_CONNECT="127.0.0.1:$KEYCONNECT_HTTP_PORT" KEYCONNECT_VERIFY_CA="$KC_STACK_COMPOSE_DIR.crt"
fi
# the full test stack includes api-b (second keyconnect-api); KC_EXTRA_PROFILE=none leaves it out
export COMPOSE_PROFILES="${KC_EXTRA_PROFILE:-api-replica}"
: "${KEYCONNECT_PYTHON:=$(command -v python3.13 || command -v python3.12 || command -v python3.11 || uv python find '>=3.11' 2>/dev/null || echo python3)}"
export KEYCONNECT_PYTHON

export KC_REPO="$root"  # overlays name repository files through it
compose_files() {
  for f in "$KC_STACK_COMPOSE_DIR"/*.yaml; do printf -- '-f %s ' "$f"; done
  # an overlay used with this slot before is remembered, so later commands see its services
  overlay=${KC_OVERLAY:-$(cat "$KC_STACK_COMPOSE_DIR.overlay" 2> /dev/null || true)}
  for o in $overlay; do printf -- '-f %s ' "$root/$o"; done  # one or more, space-separated
}
compose() {
  [ -d "$KC_STACK_COMPOSE_DIR" ] || { echo "test-stack: slot $n is not deployed (ops/test-stack.sh $n up)" >&2; exit 1; }
  # leading compose options of the caller (`-f <overlay>`, `--profile <p>`) go before the command
  extra=""
  while [ $# -gt 1 ]; do
    case "$1" in
      -f | --file | --profile) extra="$extra $1 $2"; shift 2 ;;
      *) break ;;
    esac
  done
  # shellcheck disable=SC2046,SC2086 # one word per file argument
  exec docker compose -p "$COMPOSE_PROJECT_NAME" $(compose_files) $extra "$@"
}

build() {
  # the images that need a build, built in parallel (KC_BUILD_CACHE=gha: GitHub Actions build cache, CI)
  pids=""
  for img in api litellm keycloak backup; do
    tag="keyconnect-local/keyconnect-$img:$KC_IMAGE_TAG"
    if [ "$1" = always ] || ! docker image inspect "$tag" > /dev/null 2>&1; then
      echo "test-stack: building $tag"
      if [ "${KC_BUILD_CACHE:-}" = gha ]; then
        docker buildx build -q --load -f "ops/$img/Dockerfile" -t "$tag" \
          --cache-from "type=gha,scope=stack-$img" --cache-to "type=gha,mode=max,scope=stack-$img" . > /dev/null &
      else
        docker build -q -f "ops/$img/Dockerfile" -t "$tag" . > /dev/null &
      fi
      pids="$pids $!"
    fi
  done
  for pid in $pids; do wait "$pid" || { echo "test-stack: an image build failed" >&2; exit 1; }; done
  for img in api litellm keycloak backup; do
    # the tests' short name for the slot's images (keyconnect/<image>:sN)
    docker tag "keyconnect-local/keyconnect-$img:$KC_IMAGE_TAG" "keyconnect/$img:$KC_IMAGE_TAG"
  done
}

case "${1:-}" in
  -f | --file | --profile)
    compose "$@"
    ;;
  up)
    shift
    want=missing
    for a in "$@"; do [ "$a" = --build ] && want=always; done
    # `up <compose options> <service...>` on a deployed slot: plain compose for those services (the last argument
    # names a service of the slot); `up [--build]` alone: build if needed, then deploy.sh up
    last=""
    for a in "$@"; do last=$a; done
    if [ -d "$KC_STACK_COMPOSE_DIR" ] && [ -n "$last" ] && [ "${last#-}" = "$last" ] \
      && grep -qs "^  $last:\$" "$KC_STACK_COMPOSE_DIR"/*.yaml; then
      if [ "$want" = always ]; then build always; fi
      compose up "$@"
    fi
    build "$want"
    if [ -z "${KC_OVERLAY:-}" ]; then
      rm -f "$KC_STACK_COMPOSE_DIR.overlay"
      exec ops/deploy.sh up "$setup"
    fi
    ops/deploy.sh up "$setup"
    echo "$KC_OVERLAY" > "$KC_STACK_COMPOSE_DIR.overlay"
    echo "test-stack: applying $KC_OVERLAY"
    # only the overlay's services and the ones it changes: the one-shot jobs (migrate, ...) exit, and --wait would
    # count that as a failure
    # the overlays' service names (top-level `services:` keys; volumes and networks are not services)
    services=""
    for o in $KC_OVERLAY; do
      services="$services $(awk '/^[a-z]/ { top = $1 } top == "services:" && /^  [a-z0-9-]+:$/ { sub(/:$/, ""); print $1 }' "$root/$o")"
    done
    # shellcheck disable=SC2086 # one word per service
    compose up -d --wait --no-deps $services
    ;;
  web)
    npm run build --prefix server/web --silent > /dev/null
    for c in keyconnect-api api-b; do
      docker cp -q server/web/dist/. "$COMPOSE_PROJECT_NAME-$c-1:/web"
    done
    echo "test-stack: the web client and the plugin of slot $n are replaced (older hashed files stay)"
    ;;
  api)
    docker build -q -f ops/api/Dockerfile -t "keyconnect-local/keyconnect-api:$KC_IMAGE_TAG" . > /dev/null
    docker tag "keyconnect-local/keyconnect-api:$KC_IMAGE_TAG" "keyconnect/api:$KC_IMAGE_TAG"
    compose up -d --wait --no-deps keyconnect-api api-b
    ;;
  deploy)
    # ops/test-stack.sh N deploy <command>: deploy.sh <command> on the slot's setup (e.g. upgrade, verify)
    shift
    exec ops/deploy.sh "$@" "$setup"
    ;;
  restore-check)
    shift
    exec ops/restore-check.sh "$1" "$2" "$setup"
    ;;
  down)
    shift
    # the overlay's services (KC_OVERLAY, or the one remembered from `up`) are not in deploy.sh's files: compose down
    # over the exported files plus the overlay, with --remove-orphans, so no container of the slot stays
    if [ -d "$KC_STACK_COMPOSE_DIR" ]; then
      # shellcheck disable=SC2046 # one word per file argument
      docker compose -p "$COMPOSE_PROJECT_NAME" $(compose_files) down --remove-orphans || true
    fi
    ops/deploy.sh down "$setup" || true
    # anything the project still has (an overlay whose file is gone, a one-off `run` container)
    left=$(docker ps -aq -f "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")
    # shellcheck disable=SC2086 # one word per container id
    if [ -n "$left" ]; then docker rm -f $left > /dev/null; fi
    if [ "${1:-}" = -v ]; then
      vols=$(docker volume ls -q -f "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")
      if [ -n "$vols" ]; then docker volume rm $vols > /dev/null; fi
      docker network rm "${COMPOSE_PROJECT_NAME}_default" > /dev/null 2>&1 || true
      rm -rf "$KC_STACK_COMPOSE_DIR" "$KC_STACK_COMPOSE_DIR.overlay"
    fi
    ;;
  *)
    compose "$@"
    ;;
esac
