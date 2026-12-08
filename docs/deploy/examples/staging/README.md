# staging

The production setup on your machine, for trying a release or a change end to end over TLS before it ships.
`ops/staging.sh up` builds the images from your checkout, copies this example to `~/.keyconnect-staging/setup`,
writes its `.env` and deploys it with `deploy.sh`. Open https://kc.localhost:8443 (trust the CA from
`ops/staging.sh ca` first).

```mermaid
flowchart LR
  browser([Browser, desktop app]) -->|https 127.0.0.1:8443| edge[edge-caddy, internal CA]
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
  api & litellm & keycloak --> postgres[(postgres)]
  api & litellm --> rediskc[(redis-kc)]
```

Differences from `single-host`: `KEYCONNECT_TLS=internal` (no ACME), only `127.0.0.1:8443` published, no port 80
(so `overlays/litellm.yaml` lets LiteLLM read `X-Forwarded-Proto` for its redirects), local images, and `verify`
connects to 127.0.0.1:8443 trusting the internal CA the edge module copies to `root.crt`.
