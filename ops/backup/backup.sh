#!/bin/sh
# Nightly encrypted dumps of the three databases (design D16). Retention and alerts: release-deployment group.
set -eu
: "${BACKUP_AGE_RECIPIENT:?set BACKUP_AGE_RECIPIENT}"
: "${BACKUP_AT:=02:00}"
set -o pipefail
dump() {
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  for db in litellm keyconnect keycloak; do
    pg_dump -Fc -h postgres -U postgres "$db" | age -r "$BACKUP_AGE_RECIPIENT" > "/backups/$db-$ts.dump.age" || return 1
  done
  echo "backup ok $ts"
}
# Operator alert row (keyconnect-api's alert sender posts it, WP-websec): open on failure, resolved on success.
alert() {
  psql -h postgres -U postgres -d keyconnect -qAt -v ON_ERROR_STOP=1 -c "$1" > /dev/null || echo "backup: alert not recorded" >&2
}
run() {
  if dump; then
    alert "update operator_alerts set resolved_at = now() where incident = 'backup_failure' and resolved_at is null"
  else
    echo "backup FAILED" >&2
    alert "insert into operator_alerts (incident, detail, sent_open, sent_resolved) values ('backup_failure', '{\"job\": \"nightly backup\"}', false, false) on conflict (incident) where resolved_at is null do nothing"
    return 1
  fi
}
# Audit retention (WP-websec): rows older than 1 year are deleted as `keyconnect_audit_purge`, the only role allowed
# to (the keyconnect-api role loses UPDATE, DELETE, TRUNCATE); the append-only trigger refuses younger rows for
# everyone. Runs at start (once the table exists) and nightly.
purge() {
  psql -h postgres -U postgres -d keyconnect -qAt -v ON_ERROR_STOP=1 <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'keyconnect_audit_purge') THEN
    CREATE ROLE keyconnect_audit_purge NOLOGIN;
  END IF;
END $$;
GRANT USAGE ON SCHEMA public TO keyconnect_audit_purge;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM keyconnect;
GRANT SELECT, DELETE ON audit_events TO keyconnect_audit_purge;
SET ROLE keyconnect_audit_purge;
DELETE FROM audit_events WHERE at < now() - interval '1 year';
SQL
}
[ "${1:-}" = "now" ] && { run; exit $?; }
[ "${1:-}" = "purge" ] && { purge; exit $?; }
touch /tmp/healthy
(for _ in $(seq 60); do purge 2> /dev/null && exit 0; sleep 10; done; echo "audit purge setup failed" >&2) &
while :; do
  [ "$(date -u +%H:%M)" = "$BACKUP_AT" ] && { run || true; purge || echo "audit purge failed" >&2; sleep 60; }
  sleep 30
done
