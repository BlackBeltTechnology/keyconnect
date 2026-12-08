# external-redis

Use this when Redis runs elsewhere (a managed service, a shared cluster). LiteLLM's cache and the KeyConnect ledger are two separate servers or databases.

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge --> api[keyconnect-api] & litellm[litellm]
  litellm --> cache[(Your Redis: cache)]
  api & litellm --> ledger[(Your Redis: ledger)]
```

1. The ledger Redis needs persistence (AOF, `appendfsync everysec`) and `maxmemory-policy noeviction`; the cache needs neither.
2. Fill the four `redis.*` slots; passwords in `.env`.
