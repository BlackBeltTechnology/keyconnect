# behind-caddy

Use this when your own Caddy already serves other sites on 443. It keeps doing TLS and forwards the three
KeyConnect hosts to KeyConnect's edge on its Docker network. Prefer to add KeyConnect's rules to your Caddy
directly, with no second Caddy? See `caddy-edge-import`.

```mermaid
flowchart LR
  user([Users]) -->|443, TLS| front[Your Caddy]
  subgraph net [Docker network caddy]
    front -->|http| edge[edge-caddy as keyconnect-edge]
  end
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
```

1. Add the block in `Caddyfile.front` to your Caddyfile (your host names), reload your Caddy.
2. `KEYCONNECT_EDGE_NETWORK`: your Caddy's network; `KEYCONNECT_TRUSTED_PROXIES`: its subnet.
3. `deploy.sh up setup.toml`.
