# Spike S3: what the realm admin plugin must contain

Four parallel analyses, merged here into one decision. Inputs: `uc-litellm.md` (LiteLLM features, UC-L), `uc-keyconnect.md`
(KeyConnect specs, UC-K), `uc-group-admin.md` (realm vs group admin split, UC-G), `scenarios.md` (29 real-life
scenarios, SC). Goal: the fewest pages that cover every scenario; realm admin = models, groups, users, provider-wide
and router-wide settings, plus incident actions; group admin = everything about their own group's order and members.

## Decisions

| Topic | Where | Why (sources) |
|---|---|---|
| Spare order (whose quota first, "Try first", strategy) | Group admin only (web client) | Each group sets its own (user direction; UC-G). The realm admin only limits which options a group may use and has a "Reset to default" for a group with no admin (SC-05). The full editor in the plugin was the heaviest widget for the rarest use (SC over-built list). |
| Default limit for new accounts | Group admin (within bounds) | Group habit; bounds cap it (UC-G 3.2). |
| Sharing bounds per group (highest limit, per-provider limit, biggest gift, leftover margin, ask expiry) | Plugin: Groups | Bounds protect owners from their own group admin (UC-K-01/02). Realm defaults stay in git (UC-K-04). |
| Allowed spare-order options per group | Plugin: Groups | Realm admin decides what is fair, group admin picks within it (UC-K-05). |
| Appoint / remove group admins | Plugin: Groups | Nobody grants themselves rights (UC-K-07). |
| Group members (read-only) and roles | Plugin: Groups, per group | People page was a read-only copy of Keycloak; members belong next to their group (UC-G 3.4, SC over-built). |
| Create groups, users, home groups, realm admins | Keycloak console | Identity and realm structure (UC-K-08/09/10/31). Group admins add new users to their own group in the web client. |
| Person view: keys, accounts, gifts of one person, "revoke all keys", "pause all accounts" | Plugin: People (search + one drawer per person) | Top gap in the scenarios: leaver, stolen laptop, team move (SC-03/04/08). Replaces the read-only People table. |
| Models: catalog, aliases, which groups may use each, cost map version | Plugin: Models | KeyConnect writes the deployments and aliases; LiteLLM's Models page shows raw rows that must not be edited (UC-L-01..04, 20). Read view plus alias form; access follows accounts (UC-K-21/22). |
| Providers: per-provider sharing limit, health, token refresh failures, pause a whole provider in an outage | Plugin: Providers | Provider-wide state is KeyConnect's (UC-L-09); outage handling is a gap (SC-07). |
| Router settings (retries, timeouts, cooldowns, fallbacks, strategy, cache) | Config in git, shown read-only in Health | Deliberate fixed values; UI knobs would conflict with KeyConnect's ledger and signature rules (UC-L-10..16, 24; UC-K-23). |
| Accounts (pool), pause / resume, gifts with "End gift" | Plugin: Accounts | Incident actions and corrections (UC-K-14/17, SC-10/17/21). Gifts fold in; asks and invites are group business. |
| Keys: search by person / prefix / last used, revoke | Plugin: Keys | Security action (UC-K-16, SC-08/09). |
| Refusals and failovers ("why was X refused?") | Plugin: Requests (the No-drop report, searchable by person, group, time) | Support needs the real past request, not a what-if (SC-06/13/19). Replaces the separate "Who answers?" page, which the user found unclear. |
| Health, alerts, drift, versions, last reconcile | Plugin: Health | One operator page instead of three (UC-K-25/26, SC-25/27). |
| Audit log | Plugin: Audit | Who changed what (UC-K-19, SC-28). |
| Usage KPIs | Link to web client metrics | No KPI page in the plugin (UC-K-28). |
| LiteLLM Logs, Guardrails (blocking/logging), MCP, Playground, API docs | LiteLLM's own pages | KeyConnect writes nothing there (UC-L-19/21/23/30). |
| Budgets, caching, LiteLLM strategy, chat, masking guardrails, LiteLLM credentials | Dropped / hidden | Conflict with the ledger or signatures (UC-L-08/13/15/17/22/24/28). |

## Resulting plugin sidebar (realm admin)

- **Setup:** Groups, Models, Providers
- **People and access:** People, Keys
- **Operations:** Accounts, Requests, Health, Audit log
- Link: Usage (opens web client metrics)

9 pages (was 12). Each page is a settings or action page; no explainer pages.

## Open questions (from the analyses, not guessed)

- When Keycloak disables a user, which of keys, sessions, accounts and gifts stop, and how fast? (SC-03)
- Pausing a whole provider: new KeyConnect capability (spec change) or a filter over "pause account"? (SC-07)
- Model aliases: does the realm admin edit them in the plugin, or only in git? (UC-L-03 says plugin form.)
