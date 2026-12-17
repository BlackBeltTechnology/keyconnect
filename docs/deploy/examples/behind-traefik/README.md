# behind-traefik

Use this when Traefik already runs on the host, owns ports 80/443 and manages certificates. KeyConnect's own
edge (the bundled Caddy with every route rule) runs behind it on plain HTTP and is reachable only on Traefik's
Docker network. Nothing of KeyConnect is published.

```mermaid
flowchart LR
  user([Users]) -->|443, TLS| traefik[Your Traefik]
  subgraph net [Docker network traefik]
    traefik -->|http| edge[edge-caddy as keyconnect-edge]
  end
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
```

1. Add `traefik/keyconnect.yml` to your Traefik's file provider, with your host names and certificate resolver.
   Its two body caps repeat the edge's (`KEYCONNECT_BODY_CAP_DEFAULT`, `KEYCONNECT_BODY_CAP_INFERENCE`): Traefik
   waits for a whole body before passing it on, so it has to refuse an oversized upload itself. Change them
   together. Both set `disableResponseBuffer: true` (Traefik 3.8 or later) so responses, the desktop app's event
   stream included, pass on as they are written; on an older Traefik, give `/api/app/events` a router without
   the buffering middleware.
2. On the entry point that serves KeyConnect (static configuration), pass paths unchanged:
   `--entryPoints.websecure.http.sanitizePath=false` and
   `--entryPoints.websecure.http.encodedCharacters.allowEncodedSlash=true`. Traefik normalizes `/a/./b` and
   refuses `%2F` by default; KeyConnect's edge must see the raw path to apply its rules (`verify` checks this).
   These options apply to every router on that entry point; if your other services rely on Traefik's path
   cleaning, give KeyConnect its own entry point.
3. `KEYCONNECT_EDGE_NETWORK`: the network your Traefik container is on (`docker inspect <traefik>`).
4. `KEYCONNECT_TRUSTED_PROXIES`: that network's subnet (`docker network inspect <network>`), so KeyConnect takes
   the client address from Traefik's `X-Forwarded-For` (and from nobody else).
5. `deploy.sh up setup.toml`. `verify` runs against your public URL, through Traefik.

| Setting | Value |
|---|---|
| `KEYCONNECT_TLS` | `off` (Traefik ends TLS) |
| `KEYCONNECT_EDGE_BIND_HTTP`, `KEYCONNECT_EDGE_BIND_HTTPS` | empty: not published |
| `KEYCONNECT_EDGE_NETWORK` | Traefik's network |
| `KEYCONNECT_TRUSTED_PROXIES` | Traefik's network subnet (never `0.0.0.0/0`) |

Want Traefik to apply the route rules itself, without the bundled Caddy? See `traefik-edge`.
