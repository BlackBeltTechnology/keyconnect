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
| [single-host](single-host/README.md) | Nothing else on the host; Let's Encrypt | bundled Caddy (ACME) |
| [own-certs](own-certs/README.md) | Your certificate files (internal CA, purchased, no port 80) | bundled Caddy (your files) |
| [behind-traefik](behind-traefik/README.md) | Traefik owns 443; KeyConnect's edge behind it on Traefik's network | your Traefik |
| [traefik-edge](traefik-edge/README.md) | Traefik owns 443 and applies the KeyConnect route rules itself (no second proxy) | your Traefik |
| [behind-caddy](behind-caddy/README.md) | Your Caddy owns 443; KeyConnect's edge behind it | your Caddy |
| [caddy-edge-import](caddy-edge-import/README.md) | Your Caddy serves KeyConnect by importing `keyconnect.caddy` (no second proxy) | your Caddy |
| [nginx-edge](nginx-edge/README.md) | nginx applies the route rules | nginx (your files) |
| [behind-load-balancer](behind-load-balancer/README.md) | A cloud load balancer, HAProxy or F5 ends TLS | your load balancer |

`behind-traefik` versus `traefik-edge`: both keep TLS at your Traefik. `behind-traefik` adds KeyConnect's own
edge (bundled Caddy) behind it, so Traefik only forwards three host names; `traefik-edge` puts every route rule
into Traefik (dynamic configuration), with two allowed differences (repeated slashes refused, no path in the
access log).

### Writing your own edge (or running locally)

Any proxy works if it meets the edge route contract (`deploy.sh verify` checks all 12 rules against it). For the
admin hosts it only has to call keyconnect-api `/internal/authz` before forwarding (Caddy `forward_auth`, Traefik
`forwardAuth`, nginx `auth_request`) and pass `X-Forwarded-Host`, `X-Forwarded-Method` and `X-Forwarded-Uri` (set by
the proxy, never taken from the client), stripping any client `X-KeyConnect-User`. Which LiteLLM writes are refused
(keys, teams, users, budgets, deployments, access groups, settings) is decided by the gate, not the proxy, so
there is no path list to copy. A gate check without method or URI is refused. On the main host, LiteLLM's MCP and
MCP sign-in paths (`/mcp`, `/mcp-rest/…`, `/<server>/mcp`, `/.well-known/oauth-…`, `/authorize`, `/token`,
`/register`) must answer 404 like its management paths (rule `management-paths`); MCP is for admins on the LiteLLM
admin host only. Event streams (`/api/app/events`)
must pass unbuffered and uncompressed, with an idle timeout above 30 seconds (rule `event-stream`).

## Data and identity: what runs elsewhere

| Example | Yours |
|---|---|
| [external-postgres](external-postgres/README.md) | Postgres (databases, roles, backups; TLS in the URL) |
| [external-redis](external-redis/README.md) | Redis cache and ledger |
| [external-keycloak](external-keycloak/README.md) | Keycloak 26 with KeyConnect's listener and theme |
| [all-external](all-external/README.md) | all three: only KeyConnect's application containers run here |

## Scale and environments

| Example | For |
|---|---|
| [litellm-replicas](litellm-replicas/README.md) | More than one LiteLLM service |
| [no-backup](no-backup/README.md) | Volumes backed up from outside; `upgrade --no-backup` |
| [staging](staging/README.md) | The production setup on your machine (`ops/staging.sh`) |
| [test](test/README.md) | The stack L2 and conformance tests run on (`ops/test-stack.sh`) |
