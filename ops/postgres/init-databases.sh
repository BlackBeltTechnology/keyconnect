#!/bin/sh
# One Postgres, three databases with separate owners: litellm, keyconnect, keycloak (design D16).
set -eu
for db in litellm keyconnect keycloak; do
  pw_var="PG_PASSWORD_$(echo "$db" | tr a-z A-Z)"
  pw=$(eval "printf %s \"\${$pw_var}\"")
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<SQL
CREATE ROLE $db LOGIN PASSWORD '$pw';
CREATE DATABASE $db OWNER $db;
REVOKE ALL ON DATABASE $db FROM PUBLIC;
SQL
done
