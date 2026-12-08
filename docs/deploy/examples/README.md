# Deployment examples

Each directory is a complete setup for `deploy.sh`: `setup.toml`, its modules (most from `_shared/modules`), its
proxy configuration and a README. Copy the directory and `_shared/` side by side, fill `.env` from
`.env.example`, adjust `setup.toml`, then `deploy.sh check setup.toml` and `deploy.sh up setup.toml`. CI deploys
every example and runs `verify` on it before a release.

## Choose

```mermaid
flowchart TD
  start([Your host]) --> proxy{A proxy already owns 443?}
  proxy -->|no| tls{Who provides certificates?}
  tls -->|Let's Encrypt| single[single-host]
  tls -->|your files| own[own-certs]
  proxy -->|Traefik| tr{Should Traefik apply the route rules itself?}
  tr -->|no, keep KeyConnect's edge behind it| bt[behind-traefik]
  tr -->|yes, one proxy| te[traefik-edge]
  proxy -->|Caddy| ca{Add KeyConnect to your Caddyfile?}
  ca -->|no, separate edge behind it| bc[behind-caddy]
  ca -->|yes, import the rules| ci[caddy-edge-import]
  proxy -->|nginx| ng[nginx-edge]
  proxy -->|a load balancer ends TLS| lb[behind-load-balancer]
  single & own & bt & te & bc & ci & ng & lb --> data{Postgres, Redis, Keycloak managed elsewhere?}
  data -->|Postgres| ep[external-postgres]
  data -->|Redis| er[external-redis]
  data -->|Keycloak| ek[external-keycloak]
  data -->|all three| ae[all-external]
```

The edge examples and the data examples combine: start from the edge example, then replace modules with
`[slots]` as the data example shows.

## Edge: who receives the traffic and owns TLS

| Example | When | TLS ends at |
|---|---|---|
| [single-host](single-host/) | Nothing else on the host; Let's Encrypt | bundled Caddy (ACME) |
| [own-certs](own-certs/) | Your certificate files (internal CA, purchased, no port 80) | bundled Caddy (your files) |
| [behind-traefik](behind-traefik/) | Traefik owns 443; KeyConnect's edge behind it on Traefik's network | your Traefik |
| [traefik-edge](traefik-edge/) | Traefik owns 443 and applies the KeyConnect route rules itself (no second proxy) | your Traefik |
| [behind-caddy](behind-caddy/) | Your Caddy owns 443; KeyConnect's edge behind it | your Caddy |
| [caddy-edge-import](caddy-edge-import/) | Your Caddy serves KeyConnect by importing `keyconnect.caddy` (no second proxy) | your Caddy |
| [nginx-edge](nginx-edge/) | nginx applies the route rules | nginx (your files) |
| [behind-load-balancer](behind-load-balancer/) | A cloud load balancer, HAProxy or F5 ends TLS | your load balancer |

`behind-traefik` versus `traefik-edge`: both keep TLS at your Traefik. `behind-traefik` adds KeyConnect's own
edge (bundled Caddy) behind it, so Traefik only forwards three host names; `traefik-edge` puts every route rule
into Traefik (dynamic configuration), with two allowed differences (repeated slashes refused, no path in the
access log).

## Data and identity: what runs elsewhere

| Example | Yours |
|---|---|
| [external-postgres](external-postgres/) | Postgres (databases, roles, backups; TLS in the URL) |
| [external-redis](external-redis/) | Redis cache and ledger |
| [external-keycloak](external-keycloak/) | Keycloak 26 with KeyConnect's listener and theme |
| [all-external](all-external/) | all three: only KeyConnect's application containers run here |

## Scale and environments

| Example | For |
|---|---|
| [litellm-replicas](litellm-replicas/) | More than one LiteLLM service |
| [no-backup](no-backup/) | Volumes backed up from outside; `upgrade --no-backup` |
| [staging](staging/) | The production setup on your machine (`ops/staging.sh`) |
| [test](test/) | The stack L2 and conformance tests run on (`ops/test-stack.sh`) |
