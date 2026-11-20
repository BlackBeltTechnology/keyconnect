#!/bin/sh
# KeyConnect server from a release bundle (release-deployment "Server release artifacts"; docs/deploy.md "Deploy from
# a release"). Run it in the extracted bundle directory, e.g. /opt/keyconnect:
#   ./install.sh init [domain]  .env from .env.example with generated secrets (once; then fill in the rest)
#   ./install.sh up             verify the release images' signatures and pull them (or load the offline image
#                               set), then start the stack and wait until it is healthy
#   ./install.sh upgrade        after extracting a newer bundle over this directory (or, to roll back, the previous
#                               one): pre-upgrade backup first, then as `up`; a failed backup changes nothing
#   ./install.sh down | backup | status
# Offline: keyconnect-server-images-<v>-<amd64|arm64>.tar.gz next to this script is checked against SHA256SUMS (when
# that file is here too) and loaded with `docker load`; nothing is pulled (compose.offline.yaml).
set -eu
cd "$(dirname "$0")"
. ./release.env
die() { echo "install: $1" >&2; exit 1; }
case $(uname -m) in
  x86_64 | amd64) ARCH=amd64 ;;
  aarch64 | arm64) ARCH=arm64 ;;
  *) die "unsupported CPU $(uname -m)" ;;
esac
IMAGES="keyconnect-server-images-$KEYCONNECT_VERSION-$ARCH.tar.gz"
OFFLINE=0
[ -f "$IMAGES" ] && OFFLINE=1

set_env() {  # set_env KEY VALUE: replace the line in .env or append it
  tmp=$(mktemp)
  K=$1 V=$2 awk 'BEGIN { k = ENVIRON["K"]; seen = 0 }
    index($0, k "=") == 1 { print k "=" ENVIRON["V"]; seen = 1; next } { print }
    END { if (!seen) print k "=" ENVIRON["V"] }' .env > "$tmp"
  cat "$tmp" > .env && rm -f "$tmp"
}

sync_env() {  # this release's version, registry, signing identity and compose files
  set_env KEYCONNECT_VERSION "$KEYCONNECT_VERSION"
  set_env KEYCONNECT_REGISTRY "$KEYCONNECT_REGISTRY"
  set_env KEYCONNECT_COSIGN_IDENTITY "$KEYCONNECT_COSIGN_IDENTITY"
  files=compose.yaml:compose.prod.yaml:compose.release.yaml
  [ "$OFFLINE" = 1 ] && files=$files:compose.offline.yaml
  [ -f compose.replicas.yaml ] && files=$files:compose.replicas.yaml  # extra LiteLLM replicas (docs/deploy.md)
  set_env COMPOSE_FILE "$files"
}

ready() {
  [ -f .env ] || die "no .env: run ./install.sh init first"
  left=$(grep -E '^[A-Z_]+=.*CHANGE_?ME' .env | cut -d= -f1 | tr '\n' ' ')
  [ -z "$left" ] || die "fill in .env first: $left"
}

load_images() {
  [ "$OFFLINE" = 1 ] || return 0
  if [ -f SHA256SUMS ]; then
    grep "  $IMAGES\$" SHA256SUMS | sha256sum -c - > /dev/null || die "$IMAGES does not match SHA256SUMS"
  else
    echo "install: no SHA256SUMS next to $IMAGES; not verified" >&2
  fi
  echo "install: loading $IMAGES"
  gunzip -c "$IMAGES" | docker load -q
}

init() {
  [ ! -f .env ] || die ".env exists; edit it instead"
  r() { openssl rand -hex 24; }
  umask 077
  while IFS= read -r line; do
    case $line in
      KEYCONNECT_ENCRYPTION_KEY=k1:CHANGE_ME) echo "KEYCONNECT_ENCRYPTION_KEY=k1:$(openssl rand -base64 32)" ;;
      *=sk-CHANGE_ME) echo "${line%%=*}=sk-$(r)" ;;
      *=CHANGE_ME) echo "${line%%=*}=$(r)" ;;
      *) echo "$line" ;;
    esac
  done < .env.example > .env
  [ -z "${1:-}" ] || set_env KEYCONNECT_DOMAIN "$1"
  sync_env
  echo "install: wrote .env with generated secrets. Set KEYCONNECT_DOMAIN and BACKUP_AGE_RECIPIENT (docs/deploy.md),"
  echo "install: keep a copy of .env off this server, then run ./install.sh up"
}

start() {
  if [ "$OFFLINE" = 0 ]; then
    ./upgrade.sh --verify-only
    docker compose pull --quiet
  fi
  docker compose up -d --wait --remove-orphans
  echo "install: KeyConnect $KEYCONNECT_VERSION is running"
}

case ${1:-} in
  init) init "${2:-}" ;;
  up) ready; sync_env; load_images; start ;;
  upgrade)
    ready
    if [ "$OFFLINE" = 0 ]; then
      sync_env; ./upgrade.sh  # verify signatures, pre-upgrade backup, pull, restart (stops before the pull on failure)
    else
      echo "install: pre-upgrade backup"
      docker compose exec -T backup /usr/local/bin/backup.sh now || die "pre-upgrade backup failed; nothing changed"
      sync_env; load_images; start
    fi ;;
  down) docker compose down ;;
  backup) docker compose exec -T backup /usr/local/bin/backup.sh now ;;
  status) docker compose ps ;;
  *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
