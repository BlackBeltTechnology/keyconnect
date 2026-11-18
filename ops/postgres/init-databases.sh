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
# WP-kpi: read-only role for the KPI cost cross-check (usage-kpis "KPI data sources"). CONNECT on litellm and
# SELECT on "LiteLLM_SpendLogs" only (no default privileges: the verification-token table stays unreadable).
# LiteLLM creates its tables later (Prisma, as owner litellm), so an event trigger grants SELECT when the table is
# created; it never fails LiteLLM's DDL. Skipped when PG_PASSWORD_LITELLM_SPEND_RO is empty (cross-check skipped).
if [ -n "${PG_PASSWORD_LITELLM_SPEND_RO:-}" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<SQL
CREATE ROLE litellm_spend_ro LOGIN PASSWORD '$PG_PASSWORD_LITELLM_SPEND_RO';
GRANT CONNECT ON DATABASE litellm TO litellm_spend_ro;
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname litellm <<'SQL'
GRANT USAGE ON SCHEMA public TO litellm_spend_ro;
CREATE FUNCTION public.kc_grant_spend_ro() RETURNS event_trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF to_regclass('public."LiteLLM_SpendLogs"') IS NOT NULL THEN
    EXECUTE 'GRANT SELECT ON public."LiteLLM_SpendLogs" TO litellm_spend_ro';
  END IF;
EXCEPTION WHEN OTHERS THEN
  RAISE WARNING 'kc_grant_spend_ro: %', SQLERRM;
END
$fn$;
CREATE EVENT TRIGGER kc_grant_spend_ro ON ddl_command_end WHEN TAG IN ('CREATE TABLE', 'ALTER TABLE')
  EXECUTE FUNCTION public.kc_grant_spend_ro();
DO $do$ BEGIN
  IF to_regclass('public."LiteLLM_SpendLogs"') IS NOT NULL THEN
    GRANT SELECT ON public."LiteLLM_SpendLogs" TO litellm_spend_ro;
  END IF;
END $do$;
SQL
fi
# WP-release (WP-websec request): the audit purge role exists from the start, so a restored `keyconnect` dump (its
# GRANTs name it; roles are not part of a per-database dump) restores into a fresh stack. The backup job's `purge`
# grants and revokes on `audit_events` once the table exists.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -c "CREATE ROLE keyconnect_audit_purge NOLOGIN;"
