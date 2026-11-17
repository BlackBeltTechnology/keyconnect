# usage-kpis Specification

## Purpose
Give every signed-in user usage KPIs for their own requests and their group's requests through a per-user KPI API and per-user metrics, with visibility enforced on the server so nothing crosses groups.

## ADDED Requirements

### Requirement: Per-user KPI API
`keyconnect-api` SHALL expose a KPI API that returns usage KPIs for an authenticated caller. Every request MUST carry a valid session or token; unauthenticated requests MUST get 401 and no data. The caller's identity, group and admin role MUST come from the Keycloak token, never from request parameters.

#### Scenario: Signed-in member reads own KPIs
- **WHEN** a signed-in member requests KPIs with scope "me" for the last 24h
- **THEN** the API returns KPIs computed only from that member's requests in the last 24 hours

#### Scenario: Unauthenticated request
- **WHEN** a request without a valid session or token calls the KPI API
- **THEN** the API responds 401 and returns no usage data

### Requirement: Scope is enforced on the server
The KPI API SHALL accept the scopes "me", "group" and "all". "me" MUST cover only the caller's requests and "group" only the caller's own group. "all" and a group filter MUST be honoured only for the Keycloak admin role. A member asking for "all" or for another group MUST NOT receive any data outside their own group.

#### Scenario: Member asks for all groups
- **WHEN** a member of group "platform" requests scope "all"
- **THEN** the API returns 403 and no data from any other group

#### Scenario: Member names another group
- **WHEN** a member of group "platform" requests scope "group" with a group filter of "research"
- **THEN** the API returns 403 and no usage, people or accounts from "research"

#### Scenario: Admin filters one group
- **WHEN** an admin requests scope "all" with group filter "research"
- **THEN** the API returns KPIs computed only from requests made by members of "research"

### Requirement: Time ranges
The KPI API SHALL support the time ranges 1h, 24h, 7d and 30d and return time series bucketed for the chosen range. An unsupported range MUST be rejected with 400.

#### Scenario: Seven day range
- **WHEN** a user requests the Overview KPIs for range 7d
- **THEN** the series cover the last 7 days in hourly buckets

#### Scenario: Unsupported range
- **WHEN** a user requests range 90d
- **THEN** the API responds 400 naming the supported ranges 1h, 24h, 7d and 30d

### Requirement: Overview KPIs
For the chosen scope and range the API SHALL return request count, success rate, total tokens, share of tokens served from prompt cache, cost at list price with the change versus the previous period of equal length, time to first token p50 and p95, requests and cost over time, top models by requests and, for group and all scopes, top people by cost.

#### Scenario: Overview for a group
- **WHEN** a member requests Overview KPIs with scope "group" for 24h
- **THEN** the response includes requests, success rate, tokens, prompt cache share, cost at list price with change versus the previous 24h, TTFT p50 and p95, top models and top people by cost

#### Scenario: No top people for scope me
- **WHEN** a user requests Overview KPIs with scope "me"
- **THEN** the response contains no top people list

### Requirement: Cost and token KPIs at list price
The API SHALL report cost, input tokens, output tokens, cache read tokens and cache hit rate, tokens by model over time, cost by provider and a per-model table (requests, input, output, cache read, cost). Cost MUST be computed at provider list price from the live model catalog, including requests served by subscription accounts. Cost for a model without a known price MUST be marked as an estimate.

#### Scenario: Subscription use is priced
- **WHEN** a user sent 1M input tokens to a Claude model through a Claude Max subscription account
- **THEN** the cost KPI counts those tokens at the model's list price per input token

#### Scenario: Unknown model price
- **WHEN** usage includes a routable model that has no price in any catalog source
- **THEN** its cost is computed from the provider sibling price and flagged as an estimate

### Requirement: Performance KPIs
The API SHALL report end-to-end latency p50 and p95, time to first token p50 and p95, output speed p50 in tokens per second, latency and time to first token over time, and a per-model table with first token p50 and p95, latency p50 and output speed.

#### Scenario: Per-model performance
- **WHEN** a user requests Performance KPIs for 24h
- **THEN** each model used in that range has a row with first token p50, first token p95, latency p50 and output speed in tok/s

### Requirement: Reliability KPIs
The API SHALL report success rate, error count, how many errors failed over to another source before reaching the tool, sticky routing hit rate (share of requests that kept their account), the number of accounts in cooldown after a 429, and errors over time split by class: quota (429), overloaded and request (4xx).

#### Scenario: Failovers are counted
- **WHEN** 41 requests in range hit an error and 37 of them succeeded on another source
- **THEN** the API reports 41 errors of which 37 failed over before reaching the tool

#### Scenario: Cooldown count
- **WHEN** two accounts in scope are paused after a provider 429 until their reset
- **THEN** the API reports 2 cooldowns

### Requirement: Account quota KPIs
For each account in scope the API SHALL return the owner, the plan, every quota window with used percent, the split of that use between owner, gifts and group, and the reset time, or for pay-per-token accounts the budget used and cap for the period. It SHALL also return the list-price value used this month beside the subscription fee, and the account status. Scope "me" MUST include the caller's own accounts and accounts of their group they can draw from.

#### Scenario: Window split
- **WHEN** a member requests Accounts KPIs for a Claude Max account whose 5h window is 72% used
- **THEN** the response shows 72% used for the 5h window, split into owner, gifts and group percentages, with the reset time

#### Scenario: Value against the fee
- **WHEN** a subscription account with a $200 monthly fee served requests worth $612 at list price this month
- **THEN** the response reports value this month $612 for the $200 fee

#### Scenario: Metered account
- **WHEN** the account is a pay-per-token key with a weekly $150 budget and $90 used
- **THEN** the response reports $90 of $150 this week and marks the value column as metered

### Requirement: People KPIs
For scope "group" (and "all" for admins) the API SHALL return, per person, requests, tokens, cost, number of own accounts and the percentage of their usage that came from other people's accounts. For scope "me" the People KPIs MUST NOT be returned.

#### Scenario: People in my group
- **WHEN** a member of "platform" requests People KPIs with scope "group"
- **THEN** the response lists only members of "platform" with requests, tokens, cost, own accounts and used from others

#### Scenario: People with scope me
- **WHEN** a user requests People KPIs with scope "me"
- **THEN** the API returns no person rows and indicates that a group scope is required

### Requirement: Usage attribution by source
Every successful request SHALL be attributed to the person who made it and to the source that served it: the person's own account, a gift (with the giver), or the group's spare tokens. KPIs and the "used from others" figure MUST be computed from this attribution.

#### Scenario: Request served by a gift
- **WHEN** a member's request is served from a gift on another member's account
- **THEN** the request counts in the member's KPIs as used from others and in the account's window split as gifts

### Requirement: Per-user metrics tool behind the same login
A full metrics tool (Grafana) SHALL be reachable for every signed-in user through the same Keycloak login, with the KPI API as its only data source and the caller's identity forwarded. It MUST apply the same scope rules as the KPI API, and the UI MUST call it "metrics" and never name the vendor.

#### Scenario: Member opens full metrics
- **WHEN** a member opens full metrics
- **THEN** the dashboards show only data the KPI API returns for that member and their group

#### Scenario: Direct query for another group
- **WHEN** a member's metrics session queries data for another group
- **THEN** the query returns no data from that group

### Requirement: Admin dashboards across groups
Dashboards that read Prometheus or the databases directly SHALL be visible only to users with the Keycloak admin role. They MAY show every group. Members MUST NOT be able to open them or query their data sources.

#### Scenario: Member tries an admin dashboard
- **WHEN** a member requests an admin dashboard by URL
- **THEN** access is denied and no cross-group data is returned

#### Scenario: Admin sees every group
- **WHEN** an admin opens an admin dashboard
- **THEN** it shows usage for all groups on the server

### Requirement: Empty results
When no requests exist in the chosen scope and range the API SHALL return zero counts and empty series with a success status, not an error.

#### Scenario: Nothing in the last hour
- **WHEN** a user with no requests in the last hour requests Overview KPIs for 1h
- **THEN** the API returns 200 with zero requests and empty series
