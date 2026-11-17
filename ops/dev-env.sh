#!/bin/sh
# Writes ops/.env with random dev secrets if it does not exist. Never use these values in production.
set -eu
cd "$(dirname "$0")"
[ -f .env ] && { echo "ops/.env exists"; exit 0; }
r() { openssl rand -hex 24; }
key=$(docker run --rm --entrypoint sh alpine:3 -c 'apk add -q age >/dev/null && age-keygen 2>/dev/null')
cat > .env <<ENV
KEYCONNECT_DOMAIN=localhost
KEYCONNECT_HTTP_PORT=8480
LITELLM_MASTER_KEY=sk-$(r)
PG_PASSWORD_ROOT=$(r)
PG_PASSWORD_LITELLM=$(r)
PG_PASSWORD_KEYCONNECT=$(r)
PG_PASSWORD_KEYCLOAK=$(r)
KC_BOOTSTRAP_ADMIN_PASSWORD=$(r)
BACKUP_AGE_RECIPIENT=$(echo "$key" | grep -o 'age1[0-9a-z]*' | head -1)
ENV
echo "$key" | grep AGE-SECRET-KEY > .backup-identity.txt
chmod 600 .env .backup-identity.txt
echo "wrote ops/.env and ops/.backup-identity.txt"
