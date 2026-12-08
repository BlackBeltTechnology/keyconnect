# traefik-edge

Use this when Traefik should be the only proxy: it applies every KeyConnect route rule itself (allowlist,
management paths, `/internal`, path cleaning, admin gate, body caps, client IP, log redaction), as tested in
`docs/research/spikes/edge-traefik.md`. Traefik 3.8 or newer.

```mermaid
flowchart LR
  user([Users]) -->|443| traefik[edge-traefik]
  traefik -->|3 POST paths| litellm[litellm]
  traefik -->|forwardAuth| api[keyconnect-api]
  traefik --> api & keycloak[keycloak]
```

Differences from the Caddy edge, allowed by the contract: repeated slashes are refused with 404 (Traefik cannot
collapse and then route), and the access log has no path (Traefik's path field includes the query).

The router and middleware rules are in `modules/edge-traefik/dynamic.yml`; adapt the host names through the
settings, not by editing it.
