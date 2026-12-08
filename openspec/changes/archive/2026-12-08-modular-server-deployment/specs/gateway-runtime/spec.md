# Spec Delta

## MODIFIED Requirements

### Requirement: Replica not ready without the ledger
A LiteLLM replica's readiness check SHALL fail until its first in-memory copy is loaded from `redis-kc`, so a replica that starts while `redis-kc` is down gets no traffic. Once ready, it stays ready.
- **The check:** the plugin's internal `/ready`, on the readiness port setting (default 4001).
- **Who checks it:** the edge health-checks it actively, whatever proxy implements the edge.
- **`redis-kc`:** may be bundled or external, at the ledger Redis address setting.

When no eligible account remains because of the family or degraded rules, the strategy SHALL return HTTP 429 `keyconnect_no_room` with `Retry-After` set to the earliest reset among the eligible (same-family or own) accounts.

#### Scenario: Cold start with the ledger down
- **WHEN** a replica starts while `redis-kc` is unreachable
- **THEN** its readiness check fails and it receives no requests until `redis-kc` is reachable and the first copy is loaded

#### Scenario: Readiness on a custom port behind the operator's edge
- **WHEN** the readiness port setting is 4101 and the operator's Traefik edge health-checks each replica's `/ready` on 4101
- **THEN** a replica that has not loaded its first copy receives no requests from Traefik
