## Why

The 0.5.0 release dry run failed two gates that cannot pass as written. 0.5.0 drops columns that 0.4 reads
(keyconnect-owns-membership), so no schema step lets 0.4 run on it. And `orjson` 3.13.0, pulled in by the pinned
LiteLLM, has critical advisories with no fixed release.

## What Changes

- A minimum rollback version is declared in `.github/rollback-floor` (0.5.0). The previous-release check skips older
  releases, fails without a declaration, and the release notes say "restore the pre-upgrade backup".
- Operator docs: the restore, break-glass and Keycloak recovery commands take the compose files from `deploy.sh export`
  (they failed with "no configuration file provided").
- The audit gate accepts named advisories of one package version only while no fixed release exists.

## Discipline Skills

security-hardening
