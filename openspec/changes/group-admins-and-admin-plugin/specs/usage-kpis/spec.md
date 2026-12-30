# Spec Delta

## ADDED Requirements

### Requirement: Usage KPIs filtered by model
`GET /api/web/kpi/usage` SHALL return, for a scope, a range and optional lists of models and people: totals, the same totals for the
period before, a time series per chosen model, totals per source, requests per hour, and a row for every model in
the range, chosen or not, so the page can offer the others. Scope rules, access checks and the time budget SHALL be those of the other KPI routes.

#### Scenario: Two models chosen
- **WHEN** Ana asks for scope "group", range 7d and models `anthropic/claude-sonnet-4-5` and `openai/gpt-5.1`
- **THEN** every total, series and source counts only these two models, and the rows still list all models of the 7 days

#### Scenario: Compared with the period before
- **WHEN** the range is 24h
- **THEN** `previous` holds the totals of the 24 hours before it for the same scope and models

#### Scenario: Another group
- **WHEN** a member of "platform" asks for group "design"
- **THEN** the answer is 403 and holds no numbers

### Requirement: Sources add up to the totals
The totals per source SHALL always hold own, gift and spare, and every other source once it has requests (`shared`, `none` for a
refusal), so their sum equals the totals.

#### Scenario: Shared provider and refusal
- **WHEN** one request was answered by a provider shared with all groups and one was refused
- **THEN** `sources` has them under `shared` and `none`, and the sum of all sources equals `totals`

### Requirement: Performance per model over time
`GET /api/web/kpi/performance` SHALL also return, for the five models of the filtered scope that cost most, the median
latency, time to first token and output speed per bucket, null where a model had no successful request.

#### Scenario: Two models in one hour
- **WHEN** in one bucket model A answered in 1, 2 and 3 seconds and model B once in 9 seconds
- **THEN** that bucket holds 2 seconds for A and 9 seconds for B

### Requirement: Model and people filters on every KPI route
Every tab route of the KPI API SHALL accept `models` and `people` (ids separated by commas, at most 50 each; empty = all) and count only
requests that match both. The filters MUST only narrow the scope, never widen it; scope "me" ignores `people`. Accounts are matched by
owner and by the models they can answer. `GET /api/web/kpi/filters` SHALL return the choices for a scope and range: the models used,
and the members plus former members with requests.

#### Scenario: A person outside the scope
- **WHEN** Ana asks for scope "group" and names a person of another group in `people`
- **THEN** the answer counts no request of that person

#### Scenario: Speed of one person
- **WHEN** Ana filters Performance by Ben for 30 days
- **THEN** latency, first token, speed and errors count only Ben's requests

#### Scenario: Too many choices
- **WHEN** a request names 51 models
- **THEN** the answer is 400

## MODIFIED Requirements

### Requirement: Model insight is shown with attribution to members and admins
Members and admins SHALL see model insight (intelligence index, median speed, median time to first token, prices) in the Performance tab, for the models used in the range, with the attribution text "Data from Artificial Analysis" linking to its site. The Performance tab SHALL show, next to each model, the caller's remaining quota: the caller's room on the accounts serving that model, one figure per account in that account's unit.

#### Scenario: Insight beside a usable model
- **WHEN** a member opens the Performance tab and a model used in the range has mapped insight data
- **THEN** the intelligence index, median speed and median time to first token are shown for that model with "Data from Artificial Analysis"

#### Scenario: Remaining quota for a model
- **WHEN** a member has 30% room on the one Claude Max account serving `anthropic/claude-sonnet-4-5`
- **THEN** the Performance tab shows 30% remaining quota next to that model

#### Scenario: Several serving accounts
- **WHEN** a member has 30% room on one account and 10% on another, both serving the same model
- **THEN** the Performance tab shows two figures, 30% and 10%, one per account
