# Spec Delta

## MODIFIED Requirements

### Requirement: Per-user KPI API
`keyconnect-api` SHALL expose a KPI API that returns usage KPIs for an authenticated caller. Every request MUST carry a valid session or token; unauthenticated requests MUST get 401 and no data. The caller's identity MUST come from the validated session or token, and the caller's group and admin role from KeyConnect's membership records (see identity), never from request parameters. KPI reads SHALL answer within p95 < 500 ms for scope group and a 30-day range with 1M `request_events` rows.

#### Scenario: KPI read latency budget
- **WHEN** KPI reads with scope "group" and range 30d run against 1M `request_events` rows
- **THEN** p95 response time is below 500 ms

#### Scenario: Signed-in member reads own KPIs
- **WHEN** a signed-in member requests KPIs with scope "me" for the last 24h
- **THEN** the API returns KPIs computed only from that member's requests in the last 24 hours

#### Scenario: Unauthenticated request
- **WHEN** a request without a valid session or token calls the KPI API
- **THEN** the API responds 401 and returns no usage data

### Requirement: People lists every member
People KPIs SHALL list every active home member of the scoped group(s) from KeyConnect's membership records (see identity), including members without requests in the range (a zero row: requests, tokens, cost and used from others 0) and members who never used KeyConnect since joining (last sign-in null). Rows SHALL be sorted by cost, then requests, descending, then by name. A person removed from the group SHALL no longer be listed; their requests stay attributed to the group they were made in.

#### Scenario: Member without requests in the range
- **WHEN** "platform" has members Ana (10 requests in the range) and Ben (none)
- **THEN** the response lists Ana first and Ben with requests 0, tokens 0, cost 0 and used from others 0

#### Scenario: Member who never signed in
- **WHEN** a realm admin adds Bob to "platform" and Bob has not signed in since
- **THEN** People for "platform" lists Bob with a zero row, signed in false and last sign-in null
- **AND** no API key or LiteLLM user is created for Bob

#### Scenario: Member removed from the group
- **WHEN** Ben made 4 requests in "platform" and is then removed from "platform" in the plugin
- **THEN** People for "platform" no longer lists Ben
- **AND** the Overview for "platform" still counts Ben's 4 requests
