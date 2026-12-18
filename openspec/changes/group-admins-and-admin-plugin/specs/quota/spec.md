## ADDED Requirements

### Requirement: Last known usage in the account views
Every window in the account views (`GET /api/app/accounts`, the web account view and the group rows) SHALL carry
`last_used_pct`, the stored percentage also when the snapshot is stale, and `observed_at`, the snapshot time (ISO 8601).
`used_pct`, `known` and `left_pct` keep their meaning: a stale window still has `used_pct` null and does not count toward
`left_pct`. The clients show the last known values for a signed-out or stale row (desktop-client "Your accounts").

#### Scenario: Stale window keeps its last value
- **WHEN** an account's 5-hour snapshot of 20% was taken 2 hours 1 minute ago
- **THEN** that window reads `known` false, `used_pct` null, `last_used_pct` 20 and `observed_at` 2 hours 1 minute ago
