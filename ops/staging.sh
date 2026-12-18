#!/usr/bin/env bash
# Local staging: the `staging` example (docs/deploy/examples/staging) on this machine under
# https://kc.localhost:8443 and gateway.kc.localhost:8443 (127.0.0.1 only, Caddy
# internal CA), deployed with deploy.sh from a copy in $KC_STAGING_DIR/setup, as an operator deploys an example.
# Images are built from this checkout and tagged as release images (keyconnect-staging/keyconnect-<svc>:0.0.0);
# the installers image is empty. Secrets, backups and config live in $KC_STAGING_DIR (default ~/.keyconnect-staging).
#   ops/staging.sh up                build images, copy the example, deploy (ends with verify)
#   ops/staging.sh ca                print the path of the edge's root CA (trust it to drop warnings)
#   ops/staging.sh down [-v]         stop (-v also deletes the staging volumes)
#   ops/staging.sh status|plan|check|verify|backup    the deploy.sh command on the staging setup
#   ops/staging.sh <compose args...> e.g. ps, logs -f keyconnect-api
set -euo pipefail

ops=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$ops")
dir=${KC_STAGING_DIR:-$HOME/.keyconnect-staging}
setup=$dir/setup/staging/setup.toml
project=keyconnect-staging
version=0.0.0
registry=keyconnect-staging
: "${KEYCONNECT_PYTHON:=$(command -v python3.13 || command -v python3.12 || command -v python3.11 || uv python find '>=3.11' 2>/dev/null || echo python3)}"
export KEYCONNECT_PYTHON KEYCONNECT_BACKUP_PATH=$dir/backups KEYCONNECT_CONFIG_DIR=$dir/config

build() {
  for svc in api litellm keycloak backup; do
    docker build -q -f "$ops/$svc/Dockerfile" -t "$registry/keyconnect-$svc:$version" "$root" > /dev/null
  done
  empty=$(mktemp -d)
  docker build -q -t "$registry/keyconnect-installers:$version" -f "$ops/installers/Dockerfile" "$empty" > /dev/null
  rmdir "$empty"
}

copy_example() {
  # the example as an operator gets it: staging/ and _shared/ side by side, symlinks dereferenced; .env kept
  mkdir -p "$dir/setup" "$dir/backups" "$dir/config"
  rm -rf "$dir/setup/_shared" "$dir/setup/staging.new"
  cp -RL "$root/docs/deploy/examples/_shared" "$dir/setup/_shared"
  cp -RL "$root/docs/deploy/examples/staging" "$dir/setup/staging.new"
  if [ -f "$dir/setup/staging/.env" ]; then cp -p "$dir/setup/staging/.env" "$dir/setup/staging.new/.env"; fi
  if [ -f "$dir/setup/staging/root.crt" ]; then cp -p "$dir/setup/staging/root.crt" "$dir/setup/staging.new/root.crt"; fi
  rm -rf "$dir/setup/staging"
  mv "$dir/setup/staging.new" "$dir/setup/staging"
  if [ ! -f "$dir/setup/staging/.env" ] && [ -f "$dir/.env" ]; then
    cp -p "$dir/.env" "$dir/setup/staging/.env"  # a staging from before deploy.sh: same secrets, same volumes
  fi
  # new staging: writes the secrets; existing: appends keys added since (LITELLM_SALT_KEY keeps the master-key value)
  KC_ENV_FILE=$dir/setup/staging/.env KC_IDENTITY_FILE=$dir/backup-identity.txt "$ops/dev-env.sh"
}

case ${1:-} in
  up)
    build
    copy_example
    "$ops/deploy.sh" up "$setup"
    echo "staging up: https://kc.localhost:8443 (gateway.kc.localhost:8443)"
    ;;
  ca)
    echo "$dir/setup/staging/root.crt"
    ;;
  down)
    "$ops/deploy.sh" down "$setup"
    if [ "${2:-}" = -v ]; then
      vols=$(docker volume ls -q -f "label=com.docker.compose.project=$project")
      if [ -n "$vols" ]; then docker volume rm $vols > /dev/null; fi
    fi
    ;;
  status | plan | check | verify | backup)
    "$ops/deploy.sh" "$1" "$setup"
    ;;
  "") sed -n '2,11p' "$0" ;;
  *) docker compose -p "$project" "$@" ;;
esac
