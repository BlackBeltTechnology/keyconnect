# Realm admin use cases, LiteLLM angle

Sources: s2 audit (`litellm-pages-a.md`, `litellm-pages-b.md`, `keyconnect-from-code.md`), `ops/litellm/config.yaml`, LiteLLM 1.109.1 router and proxy settings.

Verdicts: PLUGIN = KeyConnect offers it (KeyConnect owns the data, or LiteLLM's page is wrong or refused). LITELLM = use LiteLLM's page as is. CONFIG = set once in git config, no UI. DROP = not needed.

Actor is the realm admin unless stated.

| ID | Actor | Goal | Trigger | Verdict | Reason |
|---|---|---|---|---|---|
| UC-L-01 | Realm admin | See which models exist (names, provider, which accounts serve them) | Before granting access, or a user asks "why no model X" | PLUGIN | Deployments are written by KeyConnect (`kc-acct-<id>`, wildcard `prefix/*`); LiteLLM's Models page shows raw rows and the admin must not edit them. |
| UC-L-02 | Realm admin | Enable or disable one provider-wide model (hide a model from everyone) | New model is bad, too costly, or retired | PLUGIN | Model list is KeyConnect's catalog and cost map; LiteLLM has no clean switch for wildcard groups. |
| UC-L-03 | Realm admin | Define a model alias (`fast` -> real model) | Teams want a stable name | PLUGIN | Aliases live in `router_settings.model_group_alias`, which KeyConnect already guards (cross-family aliases removed); a plugin form can enforce the same-family rule up front instead of silent removal. |
| UC-L-04 | Realm admin | Give a group access to a set of models (allow list per group) | Onboard a group, or limit an expensive model | PLUGIN | Teams and access groups are KeyConnect-owned; LiteLLM Teams and Access Groups pages refuse writes. Needs one screen: group -> models. |
| UC-L-05 | Group admin | See which models their group may use | User asks what they can call | LITELLM | Read only; the web client shows it. No admin plugin screen needed. (Out of scope here: web client.) |
| UC-L-06 | Realm admin | Connect, pause, remove a provider account (OAuth subscription) | Account joins, breaks, or leaves | PLUGIN | `kc_status`, `kc_paused_by`, `admin_disabled` are KeyConnect state; editing the deployment in LiteLLM is treated as drift. |
| UC-L-07 | Realm admin | See account health (token expiry, status, owner, group) | Alerts, "model fails" reports | PLUGIN | `kc_*` fields and ledger quota live in KeyConnect; LiteLLM shows no quota. |
| UC-L-08 | Realm admin | Store provider API keys (Credentials page) | Add an API-key provider | DROP | Foreign deployments are disabled and get no traffic; only OAuth accounts route. If API-key providers are wanted later, add them as KeyConnect accounts, not via LiteLLM Credentials. |
| UC-L-09 | Realm admin | Set a provider-wide default (e.g. which provider families are on) | Provider outage or policy | PLUGIN | Provider-wide setting belongs to KeyConnect's provider definitions, not LiteLLM. |
| UC-L-10 | Realm admin | Tune retries, retry-after | Rare tuning | CONFIG | `num_retries: 1`, `retry_after: 0` are deliberate; the strategy skips the failed deployment itself. UI writes are rejected anyway (config wins). |
| UC-L-11 | Realm admin | Tune timeouts (first byte 120 s, whole answer 600 s) | Rare tuning | CONFIG | `timeout`, `stream_timeout`, `STREAM_TOTAL_S` are paired; one git change keeps them consistent. |
| UC-L-12 | Realm admin | Cooldowns | Account keeps failing | CONFIG | `disable_cooldowns: true`; KeyConnect's ledger decides health. A UI knob would conflict. |
| UC-L-13 | Realm admin | Routing strategy | Change how requests pick accounts | DROP | KeyConnect's own strategy is fixed (own account, gifts, spare order). Group admins own spare order in the web client. LiteLLM's strategy page does nothing here. |
| UC-L-14 | Realm admin | Fallbacks between models | Model outage | CONFIG | Off by default (no silent switches, thinking signatures break across providers). If enabled later, same-family only, set in git. The guard already strips cross-family entries. |
| UC-L-15 | Realm admin | Context-window and content-policy fallbacks | Long prompts | DROP | Silent model swap risks lost signatures and surprise to users. Return the error instead. |
| UC-L-16 | Realm admin | Set key limits (rpm 120, parallel 8) | Abuse or heavy users | CONFIG | KeyConnect reconciles these back every 5 min; change the constant in config. Per-group override only if a real need shows up. |
| UC-L-17 | Realm admin | LiteLLM budgets (key, team, user max_budget) | Cost control | DROP | KeyConnect writes none; quota is KeyConnect's ledger and sharing. Budgets page would give a second, conflicting limit. Hide it. |
| UC-L-18 | Realm admin | See group and user usage and quota | Review use, bill back | PLUGIN | KPIs come from the ledger; LiteLLM Usage knows spend only. |
| UC-L-19 | Realm admin | Search request logs, find a failed request | Support case | LITELLM | Logs page reads spend logs and works as is. Prompts are not stored (`store_prompts_in_spend_logs: false`), so no privacy gap. Add a KeyConnect request id link only if cheap. |
| UC-L-20 | Realm admin | Cost map and prices (reload) | New model prices | PLUGIN | The cost map is served by keyconnect-api (hourly catalog); LiteLLM's reload button would be wrong. Show version and last refresh only. |
| UC-L-21 | Realm admin | Guardrails (block rules) | Policy need | LITELLM | Blocking and logging guardrails are untouched by KeyConnect, so LiteLLM's page is fine. Note: applying them to keys or teams by metadata needs a licence, and content-modifying (mask) ones are forced off by the guard because they would alter prompts. |
| UC-L-22 | Realm admin | Mask PII in prompts | Compliance | DROP | Guard forces masking guardrails off (message integrity, signatures). Not offered. |
| UC-L-23 | Realm admin | MCP servers | Offer tools to users | LITELLM | Left admin-owned and untouched; LiteLLM's page works as is. Revisit only if group-level access is needed. |
| UC-L-24 | Realm admin | Response cache | Save cost | DROP | Hook forces `no-cache` on every request; cache hides drops and breaks quota counting. Hide the page. |
| UC-L-25 | Realm admin | Logging callbacks (Langfuse, etc.), alerts | Send traces to a tool | CONFIG | `litellm_settings.callbacks` is config-owned (UI writes rejected) and holds the KeyConnect handler. Add extra callbacks in git. |
| UC-L-26 | Realm admin | Alerts about KeyConnect events (foreign objects, vanished deployments, guard hits) | Something drifts | PLUGIN | The alerts come from KeyConnect reconcile; show them in one list with the audit trail. |
| UC-L-27 | Realm admin | Create or edit keys, teams, users, access groups in LiteLLM | Habit | DROP | Refused by the gate; a key without `kc_user` cannot call models. Show these through the plugin (UC-L-04, group and user screens). |
| UC-L-28 | Realm admin | Pass-through endpoints, agents, vector stores, prompts, search tools, tags, policies, Lens, Moyai, Chat | Curiosity | DROP | Not part of the product; hide with config where a switch exists (`enable_chat_ui` false already). |
| UC-L-29 | Realm admin | LiteLLM SSO, UI theme, allowed IPs, telemetry | Setup | CONFIG | Set once in git or env (SSO via Keycloak, seat gate on admin hosts). |
| UC-L-30 | Realm admin | Playground (test a model with own key) | Check a model works | LITELLM | Works as is with a KeyConnect key; no data written. |

## Notes

- LiteLLM rejects UI writes to any key that `config.yaml` owns. So every CONFIG item above is also safe: nobody can change it by accident in the UI.
- PLUGIN list in short: model catalog and enable/disable (01, 02), aliases (03), model access per group (04), accounts (06, 07), provider-wide switches (09), usage and quota (18), cost map status (20), alerts and audit (26).
- Nothing here needs a router settings form. The only router knobs a realm admin touches are aliases (and, if ever, same-family fallbacks).
- Open question: are API-key providers (not OAuth) in scope? If yes, UC-L-08 changes to PLUGIN (an account type), never to LiteLLM Credentials.
- Open question: does the realm admin need a per-group model allow list, or only per-model on/off for everyone? UC-L-04 is the larger piece of work.
- Unverified: whether LiteLLM Models-page edits on `kc-acct` rows are blocked at write time or only reconciled after (s2 says reconciled).
- Items hidden from the LiteLLM sidebar cannot be hidden from proxy admins by LiteLLM config (no setting), so DROP means "unused and documented", or a trimmed UI via `LITELLM_UI_PATH`.
