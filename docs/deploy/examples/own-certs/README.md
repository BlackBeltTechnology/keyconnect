# own-certs

Use this when certificates come from you, not from Let's Encrypt: an internal CA, a purchased certificate, or a
host that cannot accept ACME challenges on port 80. Everything else is as in `single-host`.

```mermaid
flowchart LR
  user([Users]) -->|443| edge[edge-caddy]
  certs[[certs/fullchain.pem, privkey.pem]] -.mounted.-> edge
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
```

1. Put your certificate and key in `certs/` (see `certs/README.md`): the certificate names the main host,
   `gateway.<host>` and `kcadmin.<host>`.
2. Fill `.env` from `.env.example`, set `KEYCONNECT_PUBLIC_URL`.
3. `deploy.sh up setup.toml`. Renewing: replace the files, then `deploy.sh up setup.toml` again.

| Setting | Value |
|---|---|
| `KEYCONNECT_TLS` | `files` |
| `KEYCONNECT_TLS_CERT`, `KEYCONNECT_TLS_KEY` | paths relative to `setup.toml` |
| `KEYCONNECT_EDGE_BIND_HTTP` | empty: port 80 is not published (no ACME) |
