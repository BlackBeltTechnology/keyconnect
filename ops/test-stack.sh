#!/bin/sh
# Run a test stack in slot N (0 = default ports) so several stacks can run side by side.
# Usage: eval "$(ops/test-stack.sh env 2)"; ops/test-stack.sh 2 up -d --wait
# Slot N: project keyconnect-sN, every published port + 10*N, own image tag sN (KC_IMAGE_TAG; default dev) so slots
# can build different code side by side. Shares ops/.env secrets.
set -eu
cd "$(dirname "$0")/.."
if [ "$1" = env ]; then
  n=$2; o=$((n * 10))
  echo "export COMPOSE_PROJECT_NAME=keyconnect-s$n KEYCONNECT_HTTP_PORT=$((8480 + o)) KC_PORT_LITELLM_A=$((14000 + o)) KC_PORT_LITELLM_B=$((14001 + o)) KC_PORT_API=$((18000 + o)) KC_PORT_API_B=$((18001 + o)) KC_PORT_REDIS_KC=$((16379 + o)) KC_PORT_KEYCLOAK=$((18081 + o)) KC_PORT_FAKE=$((19000 + o)) KC_KEYCLOAK_ADMIN_URL=http://127.0.0.1:$((18081 + o))/auth KC_IMAGE_TAG=s$n"
  exit 0
fi
n=$1; shift
eval "$(sh "$0" env "$n")"
# KC_EXTRA_PROFILE=api-replica adds api-b (second keyconnect-api).
exec docker compose -f ops/compose.yaml -f ops/compose.test.yaml --profile replicas ${KC_EXTRA_PROFILE:+--profile "$KC_EXTRA_PROFILE"} "$@"
