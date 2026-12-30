# plugin

The KeyConnect plugin in the LiteLLM admin site (spec admin-plugin, design D7, D8, D20, D21): authentication of the
plugin frame, its Health checks and the Keycloak user admin of "Add people". Routes: `routes/plugin/`.

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. See change: group-admins-and-admin-plugin. |
| `auth.py` | `verify_claim` (Fernet with `KC_PLUGIN_AUTH_KEY`, plugin `keyconnect`, unexpired, user), `derive_key`, `exchange` (claim user = gate session user, `keyconnect-admin` from the records -> opaque token, hashed in redis-kc `kc:api:pluginsess:*`, bound to the gate session, TTL = gate session), `csrf_for`, deps `plugin_admin` (`Admin`: gate + plugin session + role every request; `PluginAdmin.auth_time`) and `plugin_writer` (`Writer`: + `X-CSRF-Token` + bucket `plugin`), `admin_host` (404 elsewhere). See change: group-admins-and-admin-plugin. `csrf_for(gate id)`: every tab of one sign-in has the same token. See change: group-admins-and-admin-plugin. |
| `health.py` | Health checks (`PROBES`: LiteLLM `/health/liveliness` + `/health/readiness`, api, Keycloak discovery, Postgres, Redis, team mirror, pending effects, versions, router settings) + `refused_edits` (`gate.refused` audit, 24 h); `Result` codes only (ok/unreachable/timeout/auth_failed/degraded/drift), raw errors scrubbed to the log under a correlation id; `tick` under a redis lock every 30 s (5 s timeout) -> `kc:api:plugin:health`; `stored`, `ordered` (issues first); service `plugin-health`. See change: group-admins-and-admin-plugin. |
| `kc_users.py` | The only Keycloak admin writes (kc-sessions): `find_by_email`, `create_user` (verified, enabled, temporary password; 409 -> `LookupError`), `remove_second_checks` (passkeys + OTP), `sign_out` (browser sessions), `set_temporary_password`, `temporary_password()` (16 unambiguous characters). See change: group-admins-and-admin-plugin. |
