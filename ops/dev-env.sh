#!/bin/sh
# Writes ops/.env with random dev secrets. Never use these values in production.
# If ops/.env exists, appends only the template keys it is missing (new secrets added by later WPs).
# KC_ENV_FILE / KC_IDENTITY_FILE write elsewhere (ops/staging.sh keeps its own secrets outside the repo).
set -eu
cd "$(dirname "$0")"
env_file=${KC_ENV_FILE:-.env}
identity=${KC_IDENTITY_FILE:-.backup-identity.txt}
r() { openssl rand -hex 24; }
template() {
cat <<ENV
KEYCONNECT_DOMAIN=localhost
KEYCONNECT_HTTP_PORT=8480
LITELLM_MASTER_KEY=sk-$(r)
LITELLM_SALT_KEY=$(r)
PG_PASSWORD_ROOT=$(r)
PG_PASSWORD_LITELLM=$(r)
PG_PASSWORD_KEYCONNECT=$(r)
PG_PASSWORD_KEYCLOAK=$(r)
KC_BOOTSTRAP_ADMIN_PASSWORD=$(r)
KEYCLOAK_WEB_CLIENT_SECRET=$(r)
KEYCLOAK_GATE_CLIENT_SECRET=$(r)
KEYCLOAK_LITELLM_CLIENT_SECRET=$(r)
KEYCLOAK_SESSIONS_CLIENT_SECRET=$(r)
KEYCONNECT_SESSION_SECRET=$(r)
KEYCONNECT_ENCRYPTION_KEY=k1:$(openssl rand -base64 32)
PG_PASSWORD_LITELLM_SPEND_RO=$(r)
KEYCONNECT_DOWNLOAD_URL_SECRET=$(r)
ENV
}
if [ -f "$env_file" ]; then
  added=0
  for line in $(template); do
    k=${line%%=*}
    if [ "$k" = LITELLM_SALT_KEY ] && ! grep -q "^$k=" "$env_file"; then
      # an existing LiteLLM database was encrypted with the master key (LiteLLM's fallback): keep it readable
      line="LITELLM_SALT_KEY=$(sed -n 's/^LITELLM_MASTER_KEY=//p' "$env_file")"
    fi
    grep -q "^$k=" "$env_file" || { echo "$line" >> "$env_file"; added=$((added + 1)); }
  done
  echo "$env_file exists; appended $added missing keys"
  exit 0
fi
key=$(docker run --rm --entrypoint sh alpine:3 -c 'apk add -q age >/dev/null && age-keygen 2>/dev/null')
{ template; echo "BACKUP_AGE_RECIPIENT=$(echo "$key" | grep -o 'age1[0-9a-z]*' | head -1)"; } > "$env_file"
echo "$key" | grep AGE-SECRET-KEY > "$identity"
chmod 600 "$env_file" "$identity"
echo "wrote $env_file and $identity"
