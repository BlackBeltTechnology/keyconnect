# Realm admin scenarios (S3 admin scope)

Purpose: test whether the 12-page KeyConnect plugin fits a realm admin's real week. Each scenario has a trigger, what the
admin must see or do, the surface used, and a verdict on the current plugin (mockups/admin-surfaces/js/plugin.js).

Sources: README.md, docs/get-started/concepts.md, docs/admins/*.md, docs/group-admins/index.md,
openspec/changes/group-admins-and-admin-plugin/proposal.md, plugin.js NAV and plugin-pages.js.

Verdict key: **Covered** (page does the job), **Partial** (can be done with workarounds or the page lacks one piece),
**Gap** (no plugin surface), **Other** (belongs in Keycloak, LiteLLM or config on purpose).

Plugin pages (NAV): Who answers?, No-drop report, Account pool, Keys, Model catalog, Gateway health, Groups and rules,
People, Gifts and asks, Usage, Audit log, Drift and alerts.

---

## A. Onboarding and offboarding

### SC-01 A new team joins
- Trigger: Head of Data says "12 people start Monday and want to share Claude and ChatGPT accounts".
- Admin does: create group and users in Keycloak, set `keyconnect.homeGroup`. Open Groups and rules, pick the new group's
  tab, set bounds (highest limit, Claude limit, biggest gift), keep the default spare order. Appoint one member as group admin.
- Must see: the group tab exists with realm defaults; after Appoint, "My group" shows in that person's web client; an audit row.
- Surface: Keycloak console, then plugin Groups and rules, then the group admin's web client.
- Edge: group exists in Keycloak with no sharing attribute (bad JSON or empty); admin appoints someone whose home group is another group.
- Verdict: **Covered** for rules and appoint. **Partial**: no "group has no accounts yet / nobody connected" readiness view, and the realm default order and default bounds are not editable (code or config only).

### SC-02 A group admin adds the 13th person, and the realm admin is asked "why can't Dana use it?"
- Trigger: Dana was added by the group admin 20 minutes ago and gets 401/403 or "no room".
- Admin does: People (is she there, which home group, last active), Keys (does she have a key, is it Suspended), Who answers? for Dana.
- Must see: home group missing, or key "Suspended: in more than one group", or no group accounts yet.
- Surface: People, Keys, Who answers?, Keycloak.
- Verdict: **Covered**. Small gap: Who answers? lists only people with a last-active time, so a person who never sent a request cannot be picked (plugin.js filters `lastActive !== null`). This is the exact "never signed in" case.

### SC-03 A person leaves the company
- Trigger: HR ticket, last day is Friday.
- Admin does: disable user in Keycloak. Then deal with what they leave behind: their keys, their subscription accounts (shared with the group), gifts they gave and received, pinned conversations.
- Must see: a list of everything tied to that person, and a one-click "revoke all keys, pause all accounts".
- Surface: Keycloak first. In the plugin: Keys (revoke one at a time), Account pool (filter by group, find owner, pause one at a time), Gifts and asks (end gifts).
- Verdict: **Gap**. People shows no disabled state and there is no per-person view. The admin must visit three pages and click one by one. Also unclear: do sessions and keys die with the Keycloak disable, and when (not documented).

### SC-04 A member moves to another team
- Trigger: Priya moves from Platform to Data.
- Admin does: change home group in Keycloak. Expect her keys to be Suspended while she is in two groups, then fine.
- Must see: Keys status Suspended then Active; her accounts and gifts do not stay in the old group's pool unexpectedly; audit rows.
- Surface: Keycloak, Keys, Account pool, Gifts and asks, Audit log.
- Edge: she owns an account with active gifts to old teammates; mid-conversation pins on her account.
- Verdict: **Partial**. Keys shows Suspended. Nothing says what happens to her accounts and gifts, and the plugin has no check "accounts whose owner's home group differs from the account's group".

### SC-05 A group admin leaves, or is unreachable
- Trigger: the only group admin of Sales quit; members cannot add a contractor.
- Admin does: Groups and rules, Sales tab, Group admins: Remove, Appoint another. Meanwhile edit the spare order or default limit for them.
- Must see: audit rows for remove and appoint; the old admin no longer sees "My group".
- Surface: Groups and rules, Audit log.
- Edge: nominee's home group is not Sales (refused); removing the last admin leaves the group with none (should be allowed, warn).
- Verdict: **Covered**. The order editor on this page is used here (realm admin edits any group's order), which is its only real-life need.

---

## B. Incidents

### SC-06 A member says "my requests are refused"
- Trigger: Bob in Platform gets `429 keyconnect_no_room` at 14:10 and messages the admin at 14:25.
- Admin does: Who answers? for Bob and the model; read the three lanes and the skipped accounts with reasons; tell Bob the retry time.
- Must see: why each account was skipped (owner limit, window full, paused, refresh failing, model not served) and the retry time.
- Surface: Who answers?, then Account pool.
- Edge: the question concerns the past, not now. The account may have room again. The page answers "now" only.
- Verdict: **Partial**. Strong for now. **Gap**: no way to look up what happened at 14:10 (the actual refusal). No-drop report lists refusals but has no search by person, no filter by group or time, and no link from a refusal to the Who answers? view. The explain also excludes people who never sent a request.

### SC-07 A provider has an outage
- Trigger: Anthropic returns 529 for 40 minutes; 8 people complain.
- Admin does: Gateway health (provider error rate, p95), No-drop report (failovers rising, refusals), tell users. Optionally pause all accounts of that provider so retries stop hammering it.
- Must see: error rate per provider now, number of requests failed over, whether any were silently dropped (must be 0), and when it ends.
- Surface: Gateway health, No-drop report, Drift and alerts, LiteLLM Logs.
- Verdict: **Partial**. Seeing is covered. **Gaps**: no provider-level pause (only one account at a time, and pausing hits owners too); no incident banner to tell users; health is last hour only, no history graph; no alert when a provider's error rate crosses a number.

### SC-08 A member's laptop is stolen
- Trigger: Security ticket, 09:05.
- Admin does: find the person's keys and revoke all. Their desktop app holds subscription tokens: disable the user in Keycloak (ends sessions), ask the owner to disconnect and reconnect accounts at the provider.
- Must see: every key of that person in one list, last-used time (was it used after the theft?), confirmation it died on all replicas, audit row.
- Surface: Keys (search by person), Keycloak, Audit log, LiteLLM Logs (requests after the theft).
- Edge: key already revoked; person has 9 keys; key is used from the thief right now; accounts stay shared and burn quota.
- Verdict: **Partial**. Revoke works and is audited. **Gaps**: no "revoke all keys of this person" (9 confirms); no filter "used in last hour" or sort by last used; no pause-all-accounts-of-person; nothing about the provider tokens on the stolen device.

### SC-09 A key leaks in a public repo
- Trigger: GitHub secret-scanning mail shows `kc-ab12...` in a repo.
- Admin does: find the key by its prefix, revoke it, check what it did, tell the owner.
- Surface: Keys, LiteLLM Logs.
- Verdict: **Partial**. Keys search matches key name and person only, not the key prefix or last characters (see spike 2.12 on key prefixes). Revoke itself is fine. No per-key request history in the plugin.

### SC-10 A subscription token stops refreshing
- Trigger: Drift alert or Gateway health shows "Refresh failing" for ChatGPT; Priya's account is closed to others.
- Admin does: Account pool filter Status = Refresh failing, open the account, read "failing since", contact the owner (email via People), owner reconnects in the desktop app.
- Must see: how long, who owns it, what it costs the group (its share of capacity), and resolution (status goes Active).
- Surface: Gateway health, Account pool, Drift and alerts, People.
- Verdict: **Covered**. Small gap: no notify-the-owner button (admin writes the mail by hand), and no list of which groups are now short of capacity.

### SC-11 Redis, Postgres or Keycloak is down
- Trigger: web client logins fail; LiteLLM answers some requests.
- Admin does: Gateway health, components row; then docker or logs on the host.
- Must see: which component, since when, and whether requests are still routed (gate fails open or closed?).
- Surface: Gateway health, then ops tooling.
- Edge: Keycloak is down, so the plugin's own sign-in may fail; the plugin cannot show its own outage.
- Verdict: **Partial**. Components are shown. No "since when", no behavior note ("requests refused" or "served from cache"), and the page is unreachable in the worst case (identity down). Break-glass access is documented elsewhere (docs/deploy.md).

### SC-12 Pinned conversation on a dead or paused account
- Trigger: an account's owner's plan lapsed; 30 conversations are pinned to it.
- Admin does: Account pool, Pins column, Pause. Check No-drop report that the next turns moved and kept thinking signatures.
- Surface: Account pool, No-drop report.
- Verdict: **Covered**.

### SC-13 Someone reports "my conversation lost its thinking" (the core promise)
- Trigger: a user says a long conversation changed answers mid-way.
- Admin does: No-drop report: find the failover, check "signatures kept"; Who answers? with the conversation key.
- Surface: No-drop report, Who answers? (conversation key box).
- Verdict: **Partial**. Report shows failovers, but there is no search by conversation key or person to find the one in question.

---

## C. Provider and model changes

### SC-14 Anthropic changes plan limits
- Trigger: Max 20x weekly window goes from 900 to 600 messages; all owners' percent figures now mean something different.
- Admin does: check which accounts are affected (provider + tier), maybe lower "Highest limit for Claude" in the affected groups, accept the clamp preview, announce.
- Must see: the plan catalog KeyConnect uses (window sizes per tier), which accounts are on that tier, and what a lower bound will clamp.
- Surface: Groups and rules (Highest limit for Claude, Save and clamp), Account pool (filter provider), config (plan table, spike 2.4 cost map).
- Verdict: **Partial**. The bound and the clamp preview are the right tools. **Gap**: no view of the plan and window definitions KeyConnect uses, so the admin cannot confirm the change was picked up or see which accounts run on stale limits. The fix itself is config or a release.

### SC-15 A new model ships
- Trigger: "claude-opus-5" appears; users ask why it is not available or why it is "unknown cost".
- Admin does: check Model catalog: is it served by any active account for the group; check cost map reload (spike 2.4) and wildcard routing (spike 2.5).
- Must see: models reachable per group, models seen in requests with no price entry, which accounts do not serve it (older plan).
- Surface: Model catalog, LiteLLM Models page (read-only), config.
- Verdict: **Partial**. Catalog is read-only and answers "can group X use it". **Gap**: no list of "models requested but unknown or unpriced", which is the real first sign of a new model.

### SC-16 A provider is added or dropped (Kimi, Z.ai, Copilot)
- Trigger: company buys Z.ai API budgets; or Gemini is retired.
- Admin does: confirm owners can connect it in the desktop app; see accounts appear; set provider bound; see models appear.
- Surface: Account pool (filter provider), Model catalog, Groups and rules.
- Verdict: **Covered** (read side). Providers themselves are code and config, by design.

### SC-17 A subscription is cancelled while gifts depend on it
- Trigger: an owner cancels Claude Pro; two people had gifts on it.
- Admin does: see gifts on the account, End gift if the owner has not, check what the receivers fall back to.
- Surface: Account pool details (gifts), Gifts and asks.
- Verdict: **Covered**.

---

## D. Cost and capacity

### SC-18 Costs spike on metered (pay-per-token) accounts
- Trigger: Z.ai bill is 5 times last week's.
- Admin does: Usage (cost and tokens, by person), Account pool (metered row shows $ of budget over 7 days), find who and which key, revoke or talk to them.
- Must see: spend per person, per key and per model over time, anomalies, and the metered account's remaining budget.
- Surface: Usage (web client metrics), Account pool, LiteLLM Logs and Spend, Keys.
- Verdict: **Partial**. Usage is a link-out to the web metrics (so the admin leaves the plugin). **Gaps**: no cost alert or budget threshold; no per-key cost in Keys; the metered budget cannot be changed by the realm admin (owner only), so a runaway account can only be paused.

### SC-19 A group is always out of room
- Trigger: Sales hits "no room" daily at 16:00.
- Admin does: look at refusals per group over a week, the pool for that group (who shares at what limit), then decide: raise bounds, ask owners to share more, add accounts, move someone.
- Surface: No-drop report, Account pool, Groups and rules, Usage (Reliability, Accounts).
- Verdict: **Partial**. Data exists in pieces. No-drop has no group filter or trend; no "capacity vs demand per group" view.

### SC-20 One person burns the shared pool
- Trigger: one member's agent loop used 40 percent of the group's spare in a day.
- Admin does: Usage per person, pause the key or talk to them; maybe lower the biggest gift or limit.
- Surface: Usage, Keys, Groups and rules.
- Edge: per-key rate or budget limit does not exist in the plugin (LiteLLM key limits are KeyConnect-managed and refused on LiteLLM pages).
- Verdict: **Partial**. Admin can only revoke the key, nothing softer. **Gap**: no per-person or per-key throttle.

---

## E. Rules, fairness, trust

### SC-21 A gift was given by mistake
- Trigger: Ben gave 50% to the wrong person, asks the admin to undo it.
- Admin does: Gifts and asks, End gift; both notified.
- Surface: Gifts and asks.
- Verdict: **Covered**. (Ben can end his own gift in the desktop app, so this needs the admin only when he is away.)

### SC-22 Owner complains that others drained his account
- Trigger: "I set 70 percent and it reached 95."
- Admin does: Account pool details (windows, "Others stop at", leftovers on/off), Audit log (did the group admin lower or the clamp change his limit), Who answers? for the others.
- Surface: Account pool, Audit log, Groups and rules (bounds).
- Verdict: **Covered**.

### SC-23 A group admin sorts the spare order in a way that looks unfair
- Trigger: the order puts the admin's own account last or a friend first.
- Admin does: Audit log (who changed it, before and after), Groups and rules (lock the "Try first (people)" chip), reset to default.
- Surface: Audit log, Groups and rules.
- Verdict: **Covered**.

### SC-24 Lowering a bound cuts people's limits
- Trigger: security asks for the highest limit to go from 90 to 60 percent.
- Admin does: change it, read the clamp list ("Save and clamp?"), save, check audit and notifications.
- Surface: Groups and rules.
- Edge: no account is affected (no dialog); a gift becomes "ends" (below 5 percent); bound lowered below the group's default limit (bounds follow).
- Verdict: **Covered**.

---

## F. Platform operations

### SC-25 LiteLLM is upgraded
- Trigger: auto-update PR is merged; conformance suites passed; deploy runs on Tuesday night.
- Admin does: after deploy check Gateway health, plugin loads inside the LiteLLM admin site, Drift and alerts has no new refusals or drift, send one test through Who answers?, run a real request.
- Must see: running LiteLLM version, KeyConnect version, reconcile last run and result, plugin iframe API still matches.
- Surface: Gateway health, Drift and alerts, ops/deploy.
- Edge: the UI plugin mechanism changes and the workspace vanishes (S1 spike); only the break-glass route remains.
- Verdict: **Gap**. No page shows versions, last reconcile run, or conformance state. Health says "Healthy" per component only.

### SC-26 Someone edits KeyConnect data in LiteLLM
- Trigger: a new admin deletes a team or edits a key limit on LiteLLM Virtual Keys; or uses the master key.
- Admin does: Drift and alerts (Refused in LiteLLM list) and Audit log (reconcile rows, "unknown admin" source).
- Surface: Drift and alerts, Audit log.
- Verdict: **Covered**. Note the "Try one" demo buttons are a docs aid and no scenario needs them in production.

### SC-27 Weekly Monday check
- Trigger: routine.
- Admin does: open the plugin: open alerts, No-drop (is dropped 0), health, refresh failures, new groups or people, last week's refusals.
- Must see: one landing view of "what needs me today".
- Surface: currently Drift and alerts, No-drop report, Gateway health in turn.
- Verdict: **Partial**. The first page is Who answers? (an investigation tool), not a status view. Alerts only show on one page and nothing pushes them out (mail, chat, webhook).

### SC-28 Audit or compliance request
- Trigger: "Who changed Finance's limits in March, and who has had admin rights?"
- Admin does: Audit log filtered by group and time, search. Export evidence. List realm admins and group admins.
- Surface: Audit log, People, Keycloak.
- Verdict: **Partial**. Filters work (but time filter is only today, 7 days, any). **Gaps**: no custom date range, no export (CSV), no filter by actor, People does not filter by role.

### SC-29 Admin access itself
- Trigger: a new second realm admin starts; the old one leaves; LiteLLM seat limit (5 seats) is reached.
- Admin does: grant `keyconnect-admin` in Keycloak; check they can sign in to LiteLLM and see the plugin; remove the old.
- Surface: Keycloak, LiteLLM sign-in; plugin footer shows name and role.
- Verdict: **Other** by design. Plugin shows identity only. No scenario needs more in the plugin.

---

## Coverage summary

| Verdict | Scenarios |
|---|---|
| Covered | SC-05, 10, 12, 16, 17, 21, 22, 23, 24, 26 |
| Partial | SC-01, 02, 04, 06, 07, 08, 09, 11, 13, 14, 15, 18, 19, 20, 27, 28 |
| Gap | SC-03, SC-25 |
| Other | SC-29 |

### Gaps, ranked by how often they bite

1. **Person view** (SC-03, 04, 08): one page or drawer per person showing keys, accounts, gifts, state (disabled, suspended), with "revoke all keys" and "pause all accounts". Today it takes three pages and one click per item.
2. **Refusal and failover lookup** (SC-06, 13, 19): No-drop report needs search by person, group, time and conversation key, plus a link into Who answers?. Who answers? must allow people who never sent a request.
3. **Version and reconcile status** (SC-25): no page tells which LiteLLM, plugin and KeyConnect versions run, or when reconcile last ran.
4. **Provider-level controls** (SC-07): pause a whole provider, an incident banner for users, error rate history and threshold alerts.
5. **Alerts that push** (SC-07, 18, 27): alerts only live on one page; no mail or webhook; no cost threshold; no landing "needs attention" view.
6. **Key search by prefix and last used** (SC-08, 09).
7. **Cost depth** (SC-18, 20): per-key cost, softer throttle than revoke, metered budget change.
8. **Model and plan facts** (SC-14, 15): unpriced or unknown models seen; plan and window definitions in use.
9. **Audit export and date range** (SC-28).
10. **Group readiness** (SC-01, 04): group has no accounts, account owner in a different group than the account.

### Over-built or weakly justified pages (no scenario needs them as built)

- **Usage** (as a page): only buttons that open web metrics in a new tab. Needed in SC-18, 19, 20, but as a page it holds no content. A sidebar link, or a cost panel in the plugin, serves better.
- **Gifts and asks, Asks and Invites tables**: only the "End gift" button is used (SC-17, 21). Asks and invites are group-admin and owner business. No realm scenario reads them. Reduce to a gifts list, or fold into Account pool details and a per-person view.
- **People**: read-only copy of Keycloak. Useful in SC-02 and 10 only as a lookup; becomes the Person view in gap 1. As is, it is weakest of all pages.
- **Model catalog**: used once (SC-15) and in a support question (SC-02). Keep, but small. Fold into Groups or Account pool as a filter if pages must be cut.
- **Order editor with preview on Groups and rules**: needed only for SC-05 and SC-23 (the group admin already has it in the web client). Keep, but it is the heaviest widget for the rarest realm-admin use.
- **Sharing bound fields: leftover margin, ask expiry, biggest gift**: no scenario changes them. SC-14 and SC-24 use highest limit and per-provider limit only.
- **Drift and alerts "Try one" refusal demo buttons**: docs aid, not for production use.
- **"Conversation key" box on Who answers?**: used in SC-13 only, fine, but is hidden in a collapsed section; keep.

### Pages with strong scenario support

Who answers? (SC-02, 06, 13, 22), Account pool (SC-03, 07, 10, 12, 14, 17, 22), Groups and rules (SC-01, 05, 14, 23, 24), Keys (SC-02, 08, 09), Audit log (SC-04, 22, 23, 26, 28), Gateway health (SC-07, 10, 11, 25), No-drop report (SC-07, 12, 13, 19), Drift and alerts (SC-10, 26, 27).

### Spec questions for the owner (not guessed here)

- When Keycloak disables a user, which of keys, sessions, accounts and gifts stop and how fast?
- Does the gate fail open or closed when Redis or Postgres is down?
- Is there a per-key or per-person spend cap anywhere, or only revoke?
- Where do the plan and window definitions live, and who updates them when a provider changes limits?
