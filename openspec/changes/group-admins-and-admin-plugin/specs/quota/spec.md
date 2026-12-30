## ADDED Requirements

### Requirement: Last known usage in the account views
Every window in the account views (`GET /api/app/accounts`, the web account view and the group rows) SHALL carry
`last_used_pct`, the stored percentage also when the snapshot is stale, and `observed_at`, the snapshot time (ISO 8601).
`used_pct`, `known` and `left_pct` keep their meaning: a stale window still has `used_pct` null and does not count toward
`left_pct`. The clients show the last known values for a signed-out or stale row (desktop-client "Your accounts").

#### Scenario: Stale window keeps its last value
- **WHEN** an account's 5-hour snapshot of 20% was taken 2 hours 1 minute ago
- **THEN** that window reads `known` false, `used_pct` null, `last_used_pct` 20 and `observed_at` 2 hours 1 minute ago

### Requirement: The price of a person's own server is entered
Connecting a provider whose endpoint the person enters and whose models have no catalog price SHALL ask for "Input price, $ per 1M tokens" and "Output price, $ per 1M tokens", both required, 0 allowed, on every place that connects an account and in `seed.yaml`.

#### Scenario: Price missing
- **WHEN** someone connects an own server without the input price
- **THEN** the connect is refused with "Enter Input price, $ per 1M tokens."

### Requirement: The entered price counts everywhere
The entered price SHALL count for every model of that account: LiteLLM's cost, the cost in `request_events` (no estimate), reservations, weekly budgets and caps. It SHALL NOT price another account's models. An account connected without a price keeps "Unknown model price".

#### Scenario: Free own server
- **WHEN** a realm admin shares an own server with both prices 0 and a $1 budget, and members send 15 requests
- **THEN** all are served and the account's spend is $0

#### Scenario: Own server with a price
- **WHEN** the prices are $0.50 and $2 and a request uses 100,000 input and 10,000 output tokens
- **THEN** its cost is $0.07, not marked as an estimate, and the weekly spend grows by $0.07

#### Scenario: Earlier requests were counted at the highest price
- **WHEN** a member's last requests on a model cost $41.71 each as an estimate and the server is connected again with price 0
- **THEN** the member's next request is served
