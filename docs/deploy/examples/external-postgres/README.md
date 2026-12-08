# external-postgres

Use this when your organisation runs Postgres (a managed service, an existing cluster). The Postgres module and the backup module are gone; four slots in `setup.toml` hold the connection URLs.

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
  api & litellm & keycloak -->|TLS| pg[(Your Postgres)]
```

1. Create the databases, roles and grants listed in `docs/deploy.md` "Your Postgres" (reference SQL there).
2. Put the role passwords in `.env`, the host in the four `db.*` slots; keep `sslmode` as your Postgres needs it.
3. Backups of Postgres are yours; `upgrade` needs `--no-backup` after your own backup (no module backs up).
