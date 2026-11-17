#!/bin/sh
# Nightly encrypted dumps of the three databases (design D16). Retention and alerts: release-deployment group.
set -eu
: "${BACKUP_AGE_RECIPIENT:?set BACKUP_AGE_RECIPIENT}"
: "${BACKUP_AT:=02:00}"
dump() {
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  for db in litellm keyconnect keycloak; do
    pg_dump -Fc -h postgres -U postgres "$db" | age -r "$BACKUP_AGE_RECIPIENT" > "/backups/$db-$ts.dump.age"
  done
  echo "backup ok $ts"
}
[ "${1:-}" = "now" ] && { dump; exit 0; }
touch /tmp/healthy
while :; do
  [ "$(date -u +%H:%M)" = "$BACKUP_AT" ] && dump && sleep 60
  sleep 30
done
