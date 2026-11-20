#!/bin/sh
# Operator upgrade (release-deployment "Operator updates by version bump", design D16). Run after changing
# KEYCONNECT_VERSION in ops/.env (by hand or a Renovate pull request in your deployment repository):
#   ops/upgrade.sh
# 1. verifies the cosign signature of every KeyConnect image of that version (keyless, GitHub release workflow
#    identity; KEYCONNECT_COSIGN_KEY=<public key file> verifies against a key instead),
# 2. takes a Postgres backup with the running `backup` service (the rollback point),
# 3. pulls, 4. restarts (`up -d --wait`; `migrate` runs before keyconnect-api).
# Any failure in 1-2 stops before the pull: the running version is unchanged.
# Rollback: set KEYCONNECT_VERSION back and run this script again (one minor at most; else restore the backup).
# `upgrade.sh --verify-only`: step 1 alone (install.sh up, first start from a release bundle).
set -eu
cd "$(dirname "$0")"
[ -f .env ] || { echo "upgrade: ops/.env not found" >&2; exit 2; }
env_get() { sed -n "s/^$1=//p" .env | tail -1; }
VERSION=$(env_get KEYCONNECT_VERSION)
[ -n "$VERSION" ] || { echo "upgrade: KEYCONNECT_VERSION is not set in ops/.env" >&2; exit 2; }
REGISTRY=${KEYCONNECT_REGISTRY:-$(env_get KEYCONNECT_REGISTRY)}
REGISTRY=${REGISTRY:-ghcr.io/keyconnect}
IDENTITY=${KEYCONNECT_COSIGN_IDENTITY:-$(env_get KEYCONNECT_COSIGN_IDENTITY)}
IDENTITY=${IDENTITY:-^https://github\.com/keyconnect/keyconnect/\.github/workflows/release\.yml@refs/tags/v}
ISSUER=https://token.actions.githubusercontent.com
KEY=${KEYCONNECT_COSIGN_KEY:-$(env_get KEYCONNECT_COSIGN_KEY)}
COSIGN_IMAGE=ghcr.io/sigstore/cosign/cosign:v2.5.3

fail() { echo "upgrade: $1; nothing pulled, the running version is unchanged" >&2; exit 1; }

cosign() {
  if command -v cosign > /dev/null 2>&1; then
    command cosign "$@"
  elif [ -n "$KEY" ]; then
    docker run --rm -v "$(cd "$(dirname "$KEY")" && pwd)/$(basename "$KEY"):/cosign.pub:ro" "$COSIGN_IMAGE" "$@"
  else
    docker run --rm "$COSIGN_IMAGE" "$@"
  fi
}

verify() {
  if [ -n "$KEY" ]; then
    k=$KEY; command -v cosign > /dev/null 2>&1 || k=/cosign.pub
    cosign verify --key "$k" "$1" > /dev/null
  else
    cosign verify --certificate-identity-regexp "$IDENTITY" --certificate-oidc-issuer "$ISSUER" "$1" > /dev/null
  fi
}

echo "upgrade: verifying signatures of $VERSION"
for name in api litellm keycloak backup installers; do
  image="$REGISTRY/keyconnect-$name:$VERSION"
  verify "$image" || fail "signature of $image does not verify"
done
[ "${1:-}" = --verify-only ] && exit 0

echo "upgrade: pre-upgrade backup"
docker compose exec -T backup /usr/local/bin/backup.sh now || fail "pre-upgrade backup failed (backup path full?)"

echo "upgrade: pulling $VERSION"
docker compose pull --quiet
echo "upgrade: restarting"
docker compose up -d --wait --remove-orphans
echo "upgrade: running $VERSION"
