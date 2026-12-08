#!/bin/sh
# Nightly encrypted dumps of the three databases (design D16): one set = `<db>-<UTC ts>.dump.age` for litellm,
# keyconnect and keycloak. A set appears only complete (written as `.part`, renamed when all three succeeded).
# Retention (`prune`): the 14 newest sets (daily) plus the first set of each ISO week (UTC) for the 8 newest weeks
# not already kept as daily. Usage: backup.sh [now|prune|purge]; no argument = scheduler at $BACKUP_AT (UTC).
set -eu
: "${BACKUP_AGE_RECIPIENT:?set BACKUP_AGE_RECIPIENT}"
: "${BACKUP_AT:=02:00}"
: "${BACKUP_DIR:=/backups}"
set -o pipefail
DBS="litellm keyconnect keycloak"
dump() {
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  for db in $DBS; do
    pg_dump -Fc -U "${PGUSER:-postgres}" "$db" | age -r "$BACKUP_AGE_RECIPIENT" > "$BACKUP_DIR/$db-$ts.dump.age.part" \
      || { rm -f "$BACKUP_DIR"/*-"$ts".dump.age.part; return 1; }
  done
  for db in $DBS; do mv "$BACKUP_DIR/$db-$ts.dump.age.part" "$BACKUP_DIR/$db-$ts.dump.age"; done
  echo "backup ok $ts"
}
# Prints the timestamps to delete: incomplete sets, then sets outside the daily/weekly windows.
expired() {
  ls "$BACKUP_DIR" | sed -nE 's/^(litellm|keyconnect|keycloak)-([0-9]{8}T[0-9]{6}Z)\.dump\.age$/\2/p' | sort | uniq -c \
    | awk -v want="$(echo $DBS | wc -w)" '
    function days(y, m, d) { y -= (m <= 2); e = int(y / 400); yoe = y - e * 400
      doy = int((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5) + d - 1
      return e * 146097 + yoe * 365 + int(yoe / 4) - int(yoe / 100) + doy - 719468 }
    $1 != want { print $2; next }
    { n++; ts[n] = $2; x = days(substr($2, 1, 4) + 0, substr($2, 5, 2) + 0, substr($2, 7, 2) + 0)
      wk[n] = x - (x + 3) % 7 }  # Monday of the ISO week
    END {
      for (i = n; i >= 1 && i > n - 14; i--) keep[i] = 1
      for (i = 1; i <= n; i++) if (!(wk[i] in first)) first[wk[i]] = i
      w = 0
      for (i = n; i >= 1 && w < 8; i--) if (first[wk[i]] == i && !keep[i]) { keep[i] = 1; w++ }
      for (i = 1; i <= n; i++) if (!keep[i]) print ts[i] }'
}
prune() {
  for ts in $(expired); do rm -f "$BACKUP_DIR"/*-"$ts".dump.age; done
}
# Operator alert row (keyconnect-api's alert sender posts it, WP-websec): open on failure, resolved on success.
alert() {
  psql -U "${PGUSER:-postgres}" -d keyconnect -qAt -v ON_ERROR_STOP=1 -c "$1" > /dev/null || echo "backup: alert not recorded" >&2
}
# WP-release: Postgres itself unreachable -> the row cannot be written, so post the failure straight to the webhook
# (same JSON shape as keyconnect-api's sender), once per failed run.
direct_alert() {
  [ -n "${KEYCONNECT_ALERT_WEBHOOK_URL:-}" ] || return 0
  body="{\"incident\": \"backup_failure\", \"status\": \"open\", \"title\": \"Nightly backup failed\", \"detail\": {\"job\": \"nightly backup\", \"postgres\": \"unreachable\"}, \"opened_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\", \"resolved_at\": null}"
  for wait in 1 2 4 0; do
    wget -q -O /dev/null --header "Content-Type: application/json" --post-data "$body" "$KEYCONNECT_ALERT_WEBHOOK_URL" && return 0
    sleep "$wait"
  done
  echo "backup: alert webhook unreachable" >&2
}
run() {
  if dump; then
    prune
    alert "update operator_alerts set resolved_at = now() where incident = 'backup_failure' and resolved_at is null"
  else
    echo "backup FAILED" >&2
    pg_isready -q -U "${PGUSER:-postgres}" -t 5 || { direct_alert; return 1; }
    alert "insert into operator_alerts (incident, detail, sent_open, sent_resolved) values ('backup_failure', '{\"job\": \"nightly backup\"}', false, false) on conflict (incident) where resolved_at is null do nothing"
    return 1
  fi
}
# Audit retention (WP-websec): rows older than 1 year are deleted as `keyconnect_audit_purge`, the only role allowed
# to (the keyconnect-api role loses UPDATE, DELETE, TRUNCATE); the append-only trigger refuses younger rows for
# everyone. Runs at start (once the table exists) and nightly.
purge() {
  psql -U "${PGUSER:-postgres}" -d keyconnect -qAt -v ON_ERROR_STOP=1 <<'SQL'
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
[ "${1:-}" = "prune" ] && { prune; exit $?; }
# Everything below talks to Postgres: its address and superuser come from libpq's environment (PGHOST, PGUSER,
# PGPASSWORD), never from this image (modular-server-deployment).
: "${PGHOST:?set PGHOST (the Postgres host)}"
[ "${1:-}" = "now" ] && { run; exit $?; }
[ "${1:-}" = "purge" ] && { purge; exit $?; }
touch /tmp/healthy
(for _ in $(seq 60); do purge 2> /dev/null && exit 0; sleep 10; done; echo "audit purge setup failed" >&2) &
while :; do
  [ "$(date -u +%H:%M)" = "$BACKUP_AT" ] && { run || true; purge || echo "audit purge failed" >&2; sleep 60; }
  sleep 30
done
