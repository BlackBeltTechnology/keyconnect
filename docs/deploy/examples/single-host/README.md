# single-host

Everything on one Docker host. The bundled Caddy is the edge: it gets certificates from Let's Encrypt (ACME) for
your domain and its `gateway.` host, and publishes ports 80 and 443. Nothing else is published.

```mermaid
flowchart LR
  user([Users, desktop app]) -->|443| edge[edge-caddy]
  subgraph host [Docker host, compose project keyconnect]
    edge --> api[keyconnect-api]
    edge --> litellm[litellm]
    edge --> keycloak[keycloak]
    litellm --> api
    api --> keycloak
    api --> redis-kc[(redis-kc)]
    litellm --> redis-kc
    litellm --> redis[(redis)]
    api --> postgres[(postgres)]
    litellm --> postgres
    keycloak --> postgres
    backup[backup] --> postgres
  end
```

## Use it

1. Copy `single-host/` and `_shared/` (keep them side by side) to the server.
2. `cp .env.example .env && chmod 600 .env`, replace every `CHANGE-ME`, and set
   `KEYCONNECT_FIRST_ADMIN_EMAIL` in `setup.toml`. SMTP (`KEYCLOAK_SMTP_HOST`, `KEYCLOAK_SMTP_FROM`) is optional, for
   security notices only.
3. In `setup.toml` set `KEYCONNECT_PUBLIC_URL` to your domain; DNS for it and `gateway.<it>`
   must point at this host, and ports 80 and 443 must be free.
4. `deploy.sh check setup.toml`, then `deploy.sh up setup.toml`. `up` ends with `verify`, the edge route contract.
5. Make the first admin's account: `docker compose -p keyconnect exec keyconnect-api /venv/bin/python -m
   keyconnect_api.jobs admin-password`. See [First admin](../../../get-started/first-admin.md).

## What to change

| You want | Set |
|---|---|
| Other admin host names | `KEYCONNECT_LITELLM_ADMIN_HOST` |
| A front proxy in front of this host | see `behind-traefik`, `behind-caddy`, `behind-load-balancer` |
| Your own Postgres or Redis | drop the module, fill its slots in `[slots]` (see `external-postgres`, `external-redis`) |
| Backups to a host directory | `KEYCONNECT_BACKUP_PATH` |
| Settings of a new server (`config/seed.yaml`, read until the first group exists) and `config.yaml` (default sharing rules, catalog) | `KEYCONNECT_CONFIG_DIR` |

Every setting with its default: `deploy.sh plan setup.toml`, and `docs/deploy.md` section 11.
