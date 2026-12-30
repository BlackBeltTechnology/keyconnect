# external-keycloak

Use this when you run Keycloak 26 yourself. It needs KeyConnect's `keyconnect` login theme (copy it from the keyconnect-keycloak image). It serves under `/auth`, and its hostname is your KeyConnect URL plus `/auth`. `keycloak-external` checks this at `check` and `up`; `realm-sync` then applies the keyconnect realm. SMTP is optional, for security notices only.

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge -->|/auth| kc[Your Keycloak]
  edge --> api[keyconnect-api] & litellm[litellm]
  api --> kc
```

1. Install the `keyconnect` theme (themes/), set `KC_HOSTNAME=<KEYCONNECT_PUBLIC_URL>/auth`, `KC_HTTP_RELATIVE_PATH=/auth`.
2. Fill `keycloak.url` (how KeyConnect's containers reach it) and the admin credentials in `.env`.
3. `deploy.sh check setup.toml` reports what is missing.
