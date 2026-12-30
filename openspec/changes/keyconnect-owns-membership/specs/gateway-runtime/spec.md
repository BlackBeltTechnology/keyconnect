# Spec Delta

## MODIFIED Requirements

### Requirement: Durable ledger state rehydrated from Postgres
Gifts, queue, cooldowns, limits, membership and sharing rules SHALL be written to Postgres (KeyConnect database, the system of record) on every change, mirrored into `redis-kc` by keyconnect-api on every change and rehydrated into `redis-kc` at start. Pins and reservations SHALL be ephemeral and MUST NOT be restored.

#### Scenario: Ledger Redis restarted empty
- **WHEN** `redis-kc` restarts with no data while account A has 1 active gift and a cooldown ending in 20 minutes
- **THEN** after rehydration the gift and the cooldown apply again before any shared source is routed
- **AND** pinned conversations route fresh on their next turn

#### Scenario: Membership change mirrored
- **WHEN** a realm admin moves Ben from group "platform" to group "research" in the plugin
- **THEN** keyconnect-api writes Ben's new group to Postgres and `redis-kc` in that request, and Ben's next request routes as group "research"
