# litellm-replicas

Use this when one LiteLLM service is not enough. Each replica is a module; `KEYCONNECT_LITELLM_UPSTREAMS` lists them, and the edge sends inference only to replicas whose plugin readiness port answers (not before their first ledger copy).

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge -->|ready only| l1[litellm] & l2[litellm-2]
  l1 & l2 --> ledger[(redis-kc)]
```

Add a replica: copy `modules/litellm-2` to `modules/litellm-3`, rename it inside, add it to `modules` and to `KEYCONNECT_LITELLM_UPSTREAMS`.
