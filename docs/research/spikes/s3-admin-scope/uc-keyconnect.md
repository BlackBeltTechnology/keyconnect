# S3 admin scope: KeyConnect features angle (realm admin use cases)

Sources: openspec/specs (litellm-admin, quota, gateway-runtime, subscription-accounts, server-configuration),
openspec/changes/group-admins-and-admin-plugin (proposal, admin-plugin spec).

Verdicts: PLUGIN-SETTINGS, PLUGIN-ACTION, PLUGIN-VIEW, GROUP-ADMIN, KEYCLOAK, CONFIG, DROP.
Actor is the realm admin (`keyconnect-admin`) unless stated.

## Use cases

| ID | Goal | Trigger | Verdict | Reason |
|---|---|---|---|---|
| UC-K-01 | Set sharing limits per group (highest limit, default limit, biggest gift, leftover margin, ask expiry) | New group, or owners need a tighter or looser fence | PLUGIN-SETTINGS | These bounds protect account owners from their own group admin, so only the realm admin sets them. Today hand-edited JSON in `keyconnect.sharing`; the plugin form replaces that. |
| UC-K-02 | Set per-provider highest limit per group | A provider's plan is costly or fragile (e.g. Claude at 50%) | PLUGIN-SETTINGS | Same attribute (`providerHighestLimit`), same form, same validation. |
| UC-K-03 | See what a lowered bound would clamp before saving | Admin lowers highest limit, provider limit or biggest gift | PLUGIN-SETTINGS | Part of the save step (clamp preview and confirm). Not a separate page. |
| UC-K-04 | Set realm-wide defaults for the same rules | Install, or policy change for all groups | CONFIG | Spec says realm defaults come from git. Groups override them in UC-K-01. |
| UC-K-05 | Choose the allowed sort keys per group (reset, headroom, planType, provider, capacity, owner) | Decide which spare-order preferences are fair, e.g. ban "owner" | PLUGIN-SETTINGS | Realm admin sets the allow-list, group admin picks only within it. Small checkbox list. |
| UC-K-06 | Set a group's default spare order | New group, or group admin absent | PLUGIN-SETTINGS (rare) | Group admin owns the order, built-in default is "reset first". Realm admin can edit any group's with the same editor (spec says so), but this is a fallback, not a daily task. Could shrink to "Reset to default". |
| UC-K-07 | Appoint or remove a group admin | A group needs someone to run it | PLUGIN-ACTION | Role grant must sit above the group; plugin lists members of that home group and grants `keyconnect-group-admin`. Audited. Refuses non-home members. |
| UC-K-08 | Create or rename a group | New team | KEYCLOAK | Groups are realm structure, spec forbids a KeyConnect screen. |
| UC-K-09 | Create user, set name, email, password | New colleague with no group | KEYCLOAK (or GROUP-ADMIN into own group) | Identity work. Group admin may add a brand new user into own group via web client. |
| UC-K-10 | Set or change a user's home group, remove a home member | Person moves team or leaves | KEYCLOAK | Touches two groups and whose accounts are usable, needs someone above both. Plugin only shows result in People. |
| UC-K-11 | Add or remove ask-only members, invites | Day-to-day membership | GROUP-ADMIN | Consent flow lives in the group admin's "My group". Realm admin only views (Gifts and asks). |
| UC-K-12 | Enable or disable a provider, set per-provider limits realm-wide | Provider unwanted, or risky | DROP (enable/disable); per-provider limit see UC-K-02 | KeyConnect has no provider switch: every LiteLLM provider is connectable, availability follows connected accounts. A switch would be new scope. If really needed, use pause (UC-K-14) or LiteLLM. The one provider-level toggle that exists, Claude Code compat, is CONFIG. |
| UC-K-13 | Turn Claude Code compat on or off | Ban risk with Anthropic | CONFIG | Spec: `compat.claudeCode.enabled` in git file, applies without restart. Rare, risky, belongs in review history. |
| UC-K-14 | Pause or resume an account for everyone | Incident, abuse, provider trouble | PLUGIN-ACTION | Overrides the owner's own use, so an incident action. Same effect as admin disable ("Paused by an admin"). Audited. |
| UC-K-15 | Delete someone else's account deployment | Account must go | DROP | Handled by LiteLLM's admin site (spec: admin delete detection) or the owner disconnecting. Pause covers the need. |
| UC-K-16 | Revoke any API key | Lost laptop, leaver | PLUGIN-ACTION | Personal credential, security action, stays with realm admin. Same path as user revoke, owner notified. |
| UC-K-17 | End a gift | Gift made by mistake | PLUGIN-ACTION | Correction. Notifies both people. Asks and invites stay read-only. |
| UC-K-18 | Find why a person's next request goes to account X or is refused | User reports 429 `keyconnect_no_room` | PLUGIN-VIEW | "Who answers?" is the main support tool. No side effects. |
| UC-K-19 | Audit who changed what | Dispute, review | PLUGIN-VIEW | Read-only audit log of every group, incl. LiteLLM-side edits caught by reconcile. |
| UC-K-20 | Check whether any message was dropped or moved | Reliability review | PLUGIN-VIEW | No-drop report, main promise of the product. |
| UC-K-21 | See the model catalog and who can reach each model | "Why can't group X use model Y?" | PLUGIN-VIEW | Derived from accounts (a model is reachable when an active account in the group serves it). Not editable here. |
| UC-K-22 | Control model catalog and model access (add model, restrict a group to models) | Policy | DROP in plugin (CONFIG for catalog sources) | Catalog is auto-fed hourly from models.dev; access follows per-account provider lists (`kc_models`). Catalog sources are git settings. Restricting by group would be new scope. LiteLLM's own model pages exist for aliases. |
| UC-K-23 | Tune failover, pinned conversations, cooldowns, token refresh | Behavior seems off | DROP (CONFIG for numbers) | These are fixed rules in the gateway spec (cooldown 60 s doubling to 15 min, 30 s to 5 min, pins revalidated, refresh timings). Only body caps and timeouts are settings, and those are env/git. Plugin shows their effects (UC-K-18, 20, 25), never edits them. |
| UC-K-24 | See account pool (windows, gifts, pins, status, cooldowns, refresh failing) | Capacity question, "why is it full?" | PLUGIN-VIEW (+ pause, UC-K-14) | One list, details drawer. No credentials or emails. |
| UC-K-25 | Check health of LiteLLM, api, Keycloak, Redis, Postgres, per-provider errors and refresh state | Outage suspicion | PLUGIN-VIEW | Read-only. Merge with Drift and alerts. |
| UC-K-26 | See open operator alerts and refused LiteLLM writes | Admin tried to edit KeyConnect-owned data in LiteLLM | PLUGIN-VIEW | Read-only, explains why a LiteLLM save was refused. |
| UC-K-27 | See all people, roles, home groups | Support, onboarding check | PLUGIN-VIEW | Read-only, edits are in Keycloak. |
| UC-K-28 | See usage KPIs for all groups | Cost or fairness review | PLUGIN-VIEW (link only) | Opens web client metrics with scope "All groups". No KPIs rendered in the plugin. |
| UC-K-29 | Deployment settings (Keycloak connection, model sources, notifications, trusted proxies, hosts, body caps, timeouts) | Operate the stack | CONFIG | Spec: changes go through git, no screen. |
| UC-K-30 | Update LiteLLM, roll back | New LiteLLM release | CONFIG | Pull request plus conformance suite. |
| UC-K-31 | Appoint realm admins, seat check (max 5) | New operator | KEYCLOAK | Role in Keycloak, seat limit enforced by gate. |

## Classification of the items asked for

| Item | Verdict | Note |
|---|---|---|
| Sharing limits per group | PLUGIN-SETTINGS | UC-K-01, 02. Realm defaults are CONFIG. |
| Allowed sort keys | PLUGIN-SETTINGS | UC-K-05. |
| Default spare order | Group admin owns it (GROUP-ADMIN); realm admin fallback edit (PLUGIN-SETTINGS, rare) | Built-in default is reset first. Simplest: realm admin sees order read-only and has "Reset to default"; full edit optional. |
| Appointing group admins | PLUGIN-ACTION | UC-K-07. |
| Creating groups | KEYCLOAK | UC-K-08. |
| Users and home groups | KEYCLOAK (new users into own group: GROUP-ADMIN) | UC-K-09, 10, 11. |
| Provider enable/disable | DROP | No such feature exists. Per-provider limits are PLUGIN-SETTINGS (UC-K-02). |
| Model catalog and model access | PLUGIN-VIEW for the catalog; model access DROP/CONFIG | UC-K-21, 22. |
| Router settings KeyConnect has (failover, pins, cooldowns, refresh) | DROP as settings, shown through views | UC-K-23. Compat switch is CONFIG. |

## Current plugin pages

| Page | Verdict | Keep? |
|---|---|---|
| Who answers? | PLUGIN-VIEW | Keep. Core support tool. Pins ("ongoing conversation") stay as collapsed option. |
| No-drop report | PLUGIN-VIEW | Keep. Proves the product promise. |
| Account pool | PLUGIN-VIEW + PLUGIN-ACTION (pause, resume) | Keep. |
| Keys | PLUGIN-VIEW + PLUGIN-ACTION (revoke) | Keep, but only if no one else can revoke (LiteLLM key page is write-refused by the gate). |
| Model catalog | PLUGIN-VIEW | Candidate to merge into Account pool as a "Models" tab, or drop. Nothing to act on. |
| Gateway health | PLUGIN-VIEW | Candidate to merge with Drift and alerts into one "Health and alerts" page. |
| Groups and rules | PLUGIN-SETTINGS + PLUGIN-ACTION (group admins) | Keep. The only settings page. |
| People | PLUGIN-VIEW | Candidate to merge into Groups and rules (members and roles per group tab). |
| Gifts and asks | PLUGIN-VIEW + PLUGIN-ACTION (end gift) | Keep, small. Could merge into Account pool as a gifts tab. |
| Usage | PLUGIN-VIEW (link) | Replace by a single sidebar link, not a page. |
| Audit log | PLUGIN-VIEW | Keep. |
| Drift and alerts | PLUGIN-VIEW | Keep, merged with Gateway health. |

## Notes

- The realm admin has exactly one settings surface (Groups and rules: bounds, per-provider limits, sort-key allow-list,
  optional spare order) and four actions (pause or resume, revoke key, end gift, appoint group admin). Everything else
  is view, Keycloak or git.
- Simplest shape: 12 pages can fold to about 6: Who answers?, Accounts (pool + models + gifts), Groups and rules
  (+ people), Keys, Audit log, Health and alerts (+ no-drop report), plus a Usage link.
- Assumption: model and provider restrictions beyond what accounts serve are not a requirement today; confirm with the
  product owner before adding any.
- Group admin edits to spare order and default limit are bounded by UC-K-01, 02, 05. That ordering is the reason those
  stay realm-admin settings.
