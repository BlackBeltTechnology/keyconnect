# caddy-edge-import

Use this when you run Caddy for other sites and want it to serve KeyConnect too, without a second proxy. Your
Caddyfile imports `keyconnect.caddy` (the KeyConnect route rules as snippets) and uses its snippets in three
site blocks. Caddy 2.8 or newer.

```mermaid
flowchart LR
  user([Users]) -->|443| caddy[Your Caddy: your sites + KeyConnect sites]
  caddy --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
  caddy --> www[your other sites]
```

Your global options block must hold the KeyConnect lines (Caddy allows them only there; see the header of
`keyconnect.caddy`): `admin off` if you do not use the admin API, `trusted_proxies` + `trusted_proxies_strict`,
and the error-log redaction (`log default` with the field list of `keyconnect_log_fields`). Without the
error-log lines, a failing upstream writes query strings and keys to your error log, and `verify` fails.

`Caddyfile` here is a complete example. The edge-caddy module runs it (`KEYCONNECT_CADDYFILE`); if your Caddy
runs elsewhere, copy `_shared/caddy/keyconnect.caddy` next to your Caddyfile and set the `KEYCONNECT_*_UPSTREAM`
environment variables for it.
