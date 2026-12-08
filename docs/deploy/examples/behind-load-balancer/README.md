# behind-load-balancer

Use this when a load balancer in front of the host ends TLS: a cloud load balancer, HAProxy, F5. It sends plain
HTTP to port 8080 with the client address in `X-Forwarded-For`. KeyConnect's edge keeps applying its route rules.

```mermaid
flowchart LR
  user([Users]) -->|443, TLS| lb[Load balancer]
  lb -->|http :8080, X-Forwarded-For| edge[edge-caddy]
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
```

1. Point the load balancer's target at this host's port 8080; let only the load balancer reach it (security
   group, firewall).
2. `KEYCONNECT_TRUSTED_PROXIES`: the load balancer's addresses. KeyConnect takes the right-most
   `X-Forwarded-For` address that is not a trusted proxy as the client.
3. The load balancer must not forward a client's own `X-Forwarded-For` unchanged as the client address
   (`haproxy.cfg` shows how). Health check: `GET /healthz` on the main host name.
