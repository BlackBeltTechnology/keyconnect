#!/usr/bin/env bash
# Local staging: the production stack (compose.yaml + compose.prod.yaml + compose.staging.yaml) on this machine
# under https://kc.localhost:8443, gateway.kc.localhost:8443 and kcadmin.kc.localhost:8443 (127.0.0.1 only, Caddy
# internal CA).
# Images are built from this checkout and tagged as release images (keyconnect-staging/keyconnect-<svc>:<version>);
# the installers image is empty. Secrets, backups and config live in $KC_STAGING_DIR (default ~/.keyconnect-staging).
#   ops/staging.sh up [svc...]   build images, start, wait healthy
#   ops/staging.sh ca      write the Caddy root certificate to $KC_STAGING_DIR/root.crt (trust it to drop warnings)
#   ops/staging.sh down    stop (add -v to delete the staging volumes)
#   ops/staging.sh <compose args...>   e.g. ps, logs -f keyconnect-api
set -euo pipefail

ops=$(cd "$(dirname "$0")" && pwd)
dir=${KC_STAGING_DIR:-$HOME/.keyconnect-staging}
export KEYCONNECT_DOMAIN=${KC_STAGING_DOMAIN:-kc.localhost}
export KEYCONNECT_VERSION=${KC_STAGING_VERSION:-0.0.0}
export KEYCONNECT_REGISTRY=keyconnect-staging
export KEYCONNECT_HTTP_PORT=""
export KEYCONNECT_HTTPS_PORT=${KC_STAGING_PORT:-8443}
export BACKUP_PATH=$dir/backups
export KEYCONNECT_CONFIG_DIR=$dir/config
export KC_IMAGE_TAG=staging
unset COMPOSE_FILE
compose=(docker compose -p keyconnect-staging --project-directory "$ops" --env-file "$dir/.env"
  -f "$ops/compose.yaml" -f "$ops/compose.prod.yaml" -f "$ops/compose.staging.yaml")

build() {
  # dev builds of this checkout, retagged under the release image names compose.prod.yaml pulls
  docker compose -p keyconnect-staging --project-directory "$ops" --env-file "$dir/.env" -f "$ops/compose.yaml" \
    build litellm keyconnect-api keycloak backup
  for svc in litellm api keycloak backup; do
    docker tag "keyconnect/$svc:staging" "$KEYCONNECT_REGISTRY/keyconnect-$svc:$KEYCONNECT_VERSION"
  done
  empty=$(mktemp -d)
  docker build -q -t "$KEYCONNECT_REGISTRY/keyconnect-installers:$KEYCONNECT_VERSION" -f "$ops/installers/Dockerfile" "$empty"
  rmdir "$empty"
}

case ${1:-} in
  up)
    shift
    mkdir -p "$dir/backups" "$dir/config"
    KC_ENV_FILE=$dir/.env KC_IDENTITY_FILE=$dir/backup-identity.txt "$ops/dev-env.sh"
    build
    "${compose[@]}" up -d --wait "$@"
    p=$KEYCONNECT_HTTPS_PORT
    echo "staging up: https://$KEYCONNECT_DOMAIN:$p (gateway.$KEYCONNECT_DOMAIN:$p, kcadmin.$KEYCONNECT_DOMAIN:$p)"
    ;;
  ca)
    "${compose[@]}" cp proxy:/data/caddy/pki/authorities/local/root.crt "$dir/root.crt"
    echo "$dir/root.crt"
    ;;
  "") sed -n '2,10p' "$0" ;;
  *) "${compose[@]}" "$@" ;;
esac
