# all-external

Use this when Postgres, Redis and Keycloak all run outside: only KeyConnect's own containers (keyconnect-api, LiteLLM, the edge and the one-shot jobs) run here. It combines `external-postgres`, `external-redis` and `external-keycloak`; read their READMEs for what each service needs.

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge --> api[keyconnect-api] & litellm[litellm]
  edge -->|/auth| kc[Your Keycloak]
  api & litellm --> pg[(Your Postgres)] & ledger[(Your Redis)]
```

Backups are yours (no backup module): `upgrade --no-backup` after your own backup.
