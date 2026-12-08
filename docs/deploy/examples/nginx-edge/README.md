# nginx-edge

Use this when nginx is your proxy and should apply the KeyConnect route rules itself, as tested in
`docs/research/spikes/edge-nginx.md`. nginx 1.27 or newer, your certificate files.

```mermaid
flowchart LR
  user([Users]) -->|443| nginx[edge-nginx]
  nginx -->|3 POST paths| litellm[litellm]
  nginx -->|auth_request| api[keyconnect-api]
  nginx --> api & keycloak[keycloak]
```

Differences from the Caddy edge, allowed by the contract: repeated slashes are refused with 404 (nginx can only
forward the decoded path after collapsing them), and the error log level is `crit` (at `error`, nginx writes the
request line with its query).

The configuration is `modules/edge-nginx/keyconnect.conf.template` (nginx fills in the `${...}` values at start).
