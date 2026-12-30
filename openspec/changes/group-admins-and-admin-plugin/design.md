# Design

## Context

See proposal.md for why. The current state that shapes the approach:

- **Prerequisite: `keyconnect-owns-membership`.** Keycloak only signs people in. Users, groups, memberships (home or
  ask-only), the roles `keyconnect-admin` and `keyconnect-group-admin`, suspensions and per-group sharing rules are
  KeyConnect records, changed through one audited membership service that updates `redis-kc` in the same request.
  This change builds on those records; it never calls Keycloak's admin API.
- **Sharing rules** are validated by `server/api/src/keyconnect_api/identity/rules.py` and mirrored to `redis-kc`.
- **Spare-token ranking** is hard-coded in `server/plugin/src/keyconnect_plugin/routing.py` `_try_item`:
  `(-spare_headroom, pins, account_id)`.
- **LiteLLM v1.109.1 UI plugins** (`general_settings.plugins`, `litellm/proxy/plugin_routes.py`):
  - the LiteLLM UI shows a registered plugin as a sidebar mode in an iframe;
  - `/api/plugins/auth-token` gives the iframe a 30-second Fernet claim `{plugin, user_id, user_role, exp}`, encrypted
    with `HMAC-SHA256(LITELLM_SALT_KEY, plugin_name)`;
  - `ANY /plugin-proxy/{name}/{path}` is `proxy_admin`-only; it strips the caller's credentials, injects
    `Authorization: Bearer <plugin_key>` and forces `CSP: sandbox` and `nosniff` on responses;
  - the plugin must serve `GET /api/plugin-manifest` and `POST /api/plugin-auth`.
- **LiteLLM licence limits** (`docs/research/litellm.md` §1.4): free SSO is capped at 5 users and team admins are an
  Enterprise feature. The seat sync gives the 5 seats to `keyconnect-admin` users only.
- **No nested groups**: groups are flat KeyConnect records.

## Goals / Non-Goals

**Goals:**
- Group admins work entirely in the web client. Realm admins work in LiteLLM through the plugin. LiteLLM stays
  unmodified.
- The spare order is a pure ranking over accounts the gate already allows. The routing latency budget is unchanged.
- One routing implementation serves both live routing and the group admin's spare-order preview.

**Non-Goals:**
- Plugin pages for gateway health, drift and alerts, the model catalog, the no-drop report, and gifts and asks
  (superseded by D16: Health, Requests and Accounts and providers cover them).
- Sort keys on caller or owner attributes, owner idle time, or LiteLLM latency. Reasons: the spare order runs inside
  the routing budget (10 ms p95), so every key must be in the ledger already (reset, headroom, plan type, provider,
  capacity, owner are); caller attributes would make the same account rank differently per caller, which breaks the
  preview and conversation pins; owner idle time and latency change every minute, so the order would flap and move
  conversations (each move costs a cache write, change fix-claude-prompt-caching). They can be added later as keys
  once they are in the ledger.
- Any Keycloak admin access for group or realm admins. Admins acting for owners: no gift, limit or queue edits.

## Decisions

### D1. Split by audience: plugin for realm admins, web client for group admins
LiteLLM cannot host group admins:
- the free tier allows 5 SSO users;
- team admins need a LiteLLM licence;
- `/plugin-proxy` is `proxy_admin`-only.

Group admins are members who already have a web client session.
- **Rejected: a separate admin site.** It means a new host, gate, CSP and session work for no audience the two
  surfaces don't already cover.
- **Rejected: everything in the web client.** Realm admins already live in LiteLLM, and a second admin surface would
  duplicate the gate and its second factor.

### D2. Group admin is a KeyConnect role scoped to the home group
`keyconnect-group-admin` is a KeyConnect role record whose group is always the holder's home group (membership). On a
home group change the membership service removes it and audits it.
- **Rejected: LiteLLM team admins.** Enterprise-only (`team_endpoints.py`: "Assigning team admins is a premium
  feature").

### D3. Group-admin writes are membership-service calls, scope checked first
- keyconnect-api checks the group admin's scope from KeyConnect's records, then calls the membership service (add
  ask-only member on accept, remove ask-only member, set home group on accept). No Keycloak call, no service account.
- **Superseded:** the earlier plan to write Keycloak users and memberships through `kc-sessions` (removed by
  `keyconnect-owns-membership`).

### D4. Joining is one transaction
- Accepting a link is one membership-service call: the link's group becomes the home group when the user has none, else an ask-only
  membership; the use is counted; audit; `redis-kc` updated. The table `group_invites` (invites by email or to a person) is gone.

### D5. New people join through a link that works once
- **User decision:** no email service and no address to type. "Invite person" makes a one-use link (7 days or the realm maximum);
  "Team link" makes one for several people. Both are the same `invite_links` row (D17); `used_by` names who used a one-person link.
- **Sign-up is Keycloak's own registration** (its registration flow, our login theme), not our own form. The person comes back signed in and
  joined; the click on "Create account" was the consent, kept in the tab's session storage.
- **The trade-off:** whoever opens the link first joins, so the dialog says to send it privately. Emails typed at sign-up are not confirmed:
  shown as "(not confirmed)", never used to find or match a person.
- **First admin and lost passwords:** `jobs admin-password` on the server (`KEYCONNECT_FIRST_ADMIN_EMAIL`), since Keycloak sends no mail.

### D6. Spare order data path
- **Storage:** `sortKeys` and `spareOrder` in the group's KeyConnect rules.
- **Realm defaults** in git config:
  - `sortKeys = [reset, headroom, planType, provider, capacity, owner]`;
  - `spareOrder = [{key: reset, dir: asc}, {key: headroom, dir: desc}]`.
- **Parsing:** `rules.py` validates as litellm-admin specifies. The membership service's rules write (task 8.15) mirrors the effective order per group into
  `redis-kc`, next to the other group rules, so routing still reads only `redis-kc`.
- **Ranking:** in `routing.py` the spare branch builds a tuple per allowed account: one element per order entry, then
  `pins`, then `account_id`.
  - `reset`: per window, compute spare headroom and take the window with the minimum. Its `reset_ms` is the value, or
    +inf when the plan has no windows.
  - `planType`, `provider`, `owner`: index in the rank list, or the list length when unlisted.
  - `capacity`: `-rate`, with unknown as +inf.
- Group admins write through `/api/web/group/settings`, which may only change `defaultLimit` and `spareOrder`. The
  plugin writes the whole attribute.
- Writes are read-modify-write with the attribute value as a compare token, so a realm admin and a group admin
  editing at once can't overwrite each other silently. The second save gets 409 "Changed by someone else, reload".

### D7. Plugin hosting (spike S1 settled by the mock)
Evidence:
- LiteLLM's UI bundle (v1.109.1) renders the active plugin as `<iframe src="${url}/">` and posts
  `{type: "litellm-auth", session_claim}` to it, with the plugin URL as target origin.
- LiteLLM's own form says `plugin_key` is only for `/plugin-proxy` and is to be left blank for iframe plugins.
- `mockups/admin-surfaces/litellm/` ran this against the pinned upstream image. The claim reached the frame and
  decrypted with the derived key.

Decision:
- The plugin `url` is `https://gateway.<domain>/kc-plugin`, served by keyconnect-api through the edge on the LiteLLM
  admin host, behind the existing gate.
- The iframe is the same origin as the LiteLLM UI. It is our code, and the gate already guards the host.
- The UI is a separate Vite entry in `server/web`, built to `/kc-plugin/`. Its API is `/kc-plugin/api/*`.
- No `plugin_key`, and `/plugin-proxy` is not used.

Layout (from reviewing the mock inside LiteLLM):
- **One plugin, not one per feature.** LiteLLM lists every plugin as its own workspace in the switcher next to AI
  Gateway, Chat and Moyai, and v1.109.1 ignores the manifest's `nav_items` (no sidebar is drawn for a plugin). So the
  plugin draws its own navigation.
- **No second top bar.** LiteLLM's bar already holds the switcher, account and theme toggle. The plugin draws only a
  sidebar and the page. The signed-in admin sits at the sidebar foot, where LiteLLM shows its account.
- **Sections split by scope,** in the style of LiteLLM's AI Gateway sidebar: Routing (Who answers?; no-drop report
  later), Accounts (account pool; health and catalog later), Groups (groups and rules; gifts and asks later),
  Oversight (audit log; drift and alerts later). Later pages are listed, dimmed.
- **Scrolling.** LiteLLM gives the frame `min-height: calc(100vh - 56px)` inside a container with `overflow: hidden`,
  so any banner above it (e.g. "Environment-credential login is enabled") pushes the frame's bottom out of view and the
  page cannot reach its last controls. The plugin sizes its shell to the visible height (an `IntersectionObserver`
  reports the frame's rect clipped by the embedding page) and scrolls the sidebar and page separately. The height is
  `100dvh` in CSS; the script sets it only while the frame is cut off, so a resized window can never keep an old height.

### D8. Claim verification
- keyconnect-api holds `KC_PLUGIN_AUTH_KEY`, the derived Fernet key `HMAC-SHA256(LITELLM_SALT_KEY, "keyconnect")`. It
  never holds the salt key itself.
- The frame posts the claim to `/kc-plugin/api/plugin-auth`. The claim is accepted when:
  - it decrypts with the derived key;
  - `plugin == "keyconnect"`;
  - `exp` is in the future;
  - `user_id` (the Keycloak subject id = KeyConnect user id, `litellm_admin/seats.py`) equals the gate session's user;
  - the membership store has `keyconnect-admin` for that user.
- On success the route sets a host-only, `SameSite=Strict`, `HttpOnly`, `Path=/kc-plugin/` plugin session cookie that
  lives as long as the gate session, and returns `{user_id, name}`. The CSRF token is held in the plugin's JavaScript
  memory only (never in `localStorage`, `sessionStorage` or the DOM), so a script in LiteLLM's UI pages cannot read it
  from storage. Accepted risk: LiteLLM's UI shares the origin, so a script running inside LiteLLM's UI (an XSS in
  LiteLLM) could still drive the plugin frame; the gate's write policy for LiteLLM paths and the plugin's rate limit and
  audit bound the damage. A separate origin for the plugin was rejected: LiteLLM's plugin loader frames only a
  same-origin path (spike S1).
- Page APIs require the gate session, the plugin session and a CSRF header on writes. Both sessions are re-checked
  against the membership store on every request. The gate alone would already authenticate the admin. The claim also
  binds the page to the LiteLLM session that opened it, so a plain link to `/kc-plugin/` does nothing.
- **Theme:** the frame is same-origin, so it follows LiteLLM's theme toggle by reading LiteLLM's stored theme and
  listening for `storage` events. The mock (cross-origin on localhost) could not, and showed a light LiteLLM bar over
  a dark plugin.

### D9. The spare-order preview reuses the routing module
- keyconnect-api imports `keyconnect_plugin.routing` and `quota` (same uv workspace). It builds the caller's snapshot
  from `redis-kc` read-only and calls a new pure `explain()`, which returns the trace that `route()` already computes
  internally.
- The trace covers per-item verdicts, the reason codes the gate uses, the sort tuples and the final choice or error.
- `route()` and `explain()` share one code path. `explain()` does not reserve, pin, mark active or record events. A
  unit test asserts the ledger is unchanged.

### D10. Clamp preview reuses the sync's clamp
- The sync's clamp ("Lowered bounds clamp stored values") is split into a pure `plan_clamps(rules, accounts, gifts)`
  and an apply step.
- The editor calls `plan_clamps` to preview. Saving writes the rules through the membership service, which applies the same plan (clamp) and mirrors the rules
  into `redis-kc` in the same request (task 8.15; the Keycloak sync that did this is removed).

## Risks / Trade-offs

- **LiteLLM's plugin API is recent (v1.89.3) and may change on auto-update** → conformance test (admin-plugin). A
  failing bump PR is not merged. The plugin is additive, so KeyConnect routing never depends on it.
- **Reset-first concentrates load on one account** → per-minute provider limits trigger the existing cooldowns and the
  next ranked account serves. Prompt caching benefits. Bucketing near-equal resets is an open question.
- **Weekly windows that reset at the same minute make `reset` tie often** → `headroom` breaks ties by default.
- **A group admin route could act on another group** → scope checks on every group-admin route from KeyConnect's
  records, L1 tests for every route against another group, rate limits and audit. No Keycloak credential is involved.
- **The plugin frame is same-origin with the LiteLLM UI** → it is first-party code behind the same gate. It gets no
  token from LiteLLM (the claim carries none), and our CSP stays as strict as the web client's.
- **Group admins learn whether an email has an account** → accepted (D5). Rate-limited and audited.
- **Default routing changes on deploy** → announced in release notes. To roll back, set the realm default
  `spareOrder` to `[{key: headroom, dir: desc}]` in config. This restores today's order with no code change.
- **LiteLLM changes how it loads plugins** (iframe `src`, the `postMessage` shape) → conformance test plus the L3
  test that opens the plugin from the LiteLLM UI. The mock's `plugin_server.py` is the reference for the contract.

## Migration Plan

0. Prerequisite: `keyconnect-owns-membership` is deployed (KeyConnect owns users, groups and roles).
1. Migration: create `group_invites` and `invite_links` (expand only).
2. No Keycloak change for this change (passkey-only flows are task 8.3).
3. LiteLLM config: add the `keyconnect` plugin (url, no key) and `LITELLM_SALT_KEY`. Compute `KC_PLUGIN_AUTH_KEY` at
   deploy from the salt key and the plugin name. Only LiteLLM gets the salt key; only keyconnect-api gets the derived
   key.
4. Edge: route `gateway.<domain>/kc-plugin/*` to keyconnect-api behind the gate. Answer `/kc-plugin/*` with 404 on
   every other host.
5. Deploy keyconnect-api and the gateway plugin together. The new default order takes effect on the next routing
   decision.

Rollback: the previous release ignores the new rule keys (unknown keys are kept, not applied) and the new tables, and
the plugin entry 404s harmlessly.

### D10b. LiteLLM's built-in chat and agents are switched off
Cross-check S2 (`docs/research/spikes/s2-litellm-admin-crosscheck/`) found three LiteLLM extras that KeyConnect does
not need and that LiteLLM gives no setting to remove:
- **Chat** (`/ui/chat/`): a chat UI on the admin's own key, on by default (`enable_chat_ui` defaults to true).
- **Moyai**: quick connect for an outside cloud coding agent. `POST /moyai/connect/exchange` is public (signed code
  only) and creates a virtual key; the key could never call models (no `kc_user`) and reconcile blocks it.
- **Aria Agent** (top bar, cmd-J): an admin agent whose tools call `/key/*`, `/team/*`, `/user/*`, `/budget/*` with the
  admin's session, a third way to change KeyConnect-owned data. Its "Hide" toggle is premium-only and per browser.

Decision: keep it lightweight. Chat: `enable_chat_ui: false` pinned in `config.yaml` (config beats the DB), so it is
greyed out. Aria: its writes hit the D11 gate policy like any other admin write. Moyai: not gated (a dedicated rule
would only make an admin's click land on a bare 403); it stays visible and unused, and a key it creates is blocked by
reconcile like any key created outside KeyConnect. The entries stay visible (removing them needs a forked UI).

LiteLLM's MCP gateway (task 8.14) is for realm admins on the admin host only. The main host never proxied it (only
three inference routes reach LiteLLM there); every shipped edge now answers its paths with an explicit 404 and the
conformance check probes them. A member key could still make LiteLLM run an MCP server from inside an inference
request (`type: "mcp"` tools naming `litellm_proxy` or a `…/mcp/<server>` address), so the plugin's pre-call hook
refuses those with 400. The address form is refused even when LiteLLM serves no such server: telling them apart would
need LiteLLM's MCP registry, an internal touchpoint, for a rare tool shape.

### D11. Admin-host write policy in the gate, not in each edge
- **What:** on the LiteLLM admin host, keyconnect-api `/internal/authz` refuses (403 "Managed by KeyConnect: change
  this in the KeyConnect workspace", logged with admin, method, path) every non-GET/HEAD/OPTIONS request to:
  `/key/*`, `/team/*`, `/user/*`, `/budget/*`, `/model/*`, `/scim/*`, `/invitation/*`, `/access_group/*`,
  `/v1/access_group*`, `/v1/unified_access_group*`, `/management/v1/{users,teams,budgets}*`,
  `/update/{ui_settings,sso_settings,internal_user_settings,default_team_settings}`. It passes `/key/health`,
  `/budget/info` (reads sent as POST), `/model/update` and `/model/{id}/update` (admin pause, reconcile puts back any
  other field). Moyai is not gated (D10b). Paths are matched after the same
  normalisation as the login block (percent-decoded until stable, `//` collapsed, lower case). Paths come from LiteLLM
  1.109.1's OpenAPI document (cross-check S2).
- **Why in the gate:** every edge already calls it (bundled Caddy `forward_auth`, Traefik `forwardAuth`, nginx
  `auth_request`, an operator's own proxy, a local install), and each already sends `X-Forwarded-Method` and
  `X-Forwarded-Uri`. One policy, one test suite, no path list to keep in sync across three proxy syntaxes, and an
  operator who installs under their own Traefik gets it without editing anything.
- **Fail closed:** a check without method or URI is refused (an edge that forgot them cannot wave a write through as
  `GET /`). Traefik and Caddy set those headers themselves and drop client values from untrusted peers.
- **Verify:** a new black-box `admin-writes` check sends writes with forged `X-Forwarded-*` headers to the admin host
  of any edge; they must never reach LiteLLM. The bundled Caddy, Traefik and nginx edges pass it unchanged.
- **Upgrades:** a LiteLLM bump that adds a write route for KeyConnect-owned data must extend the list; the conformance
  suite diffs LiteLLM's OpenAPI against it (task 6.7).

### D12. Plugin pages (approved mock; page list superseded by D16)
- **What:** twelve pages in four sections, approved on the mock (`mockups/admin-surfaces/plugin.html`, run inside
  LiteLLM 1.109.1). Routing: Who answers?, No-drop report. Accounts: Account pool, Keys, Model catalog, Gateway
  health. Groups: Groups and rules, People, Gifts and asks. Oversight: Usage, Audit log, Drift and alerts.
- **Layout rules from the mock review:** one answer first, then at most one table per question; details in a drawer,
  not in extra columns; settings as one form with a save bar shown only when something changed; no "later" entries.
  Groups is master-detail: a list of groups (name, member count, group admin) beside the chosen group's form, not
  tabs, because tabs stop scaling past a handful of groups and hide who runs each one. Styling is KeyConnect's own
  (the web client's tokens and components, shared by plugin and web client), not LiteLLM's.
- **Scope cuts (decided):**
  - **Model catalog is read-only.** A model is reachable for a group exactly when an active account there serves it;
    an "offered" switch would be a second, conflicting gate.
  - **Usage is a link, not a copy.** usage-kpis keeps KPIs in the web client's metrics tabs; the plugin page opens them
    with scope "All groups". LiteLLM's Usage page counts by key and team, which shows no people.
  - **Keys: revoke only.** Admin revoke reuses identity's self-revoke path (all replicas, cache bust), notifies the
    owner and is audited. No manual suspend: suspension stays the automatic "more than one group" state.
- **Writes added:** key revoke and end gift, both through the existing audited, rate-limited plugin write path.
- **Refusals stored:** the gate writes each D11 refusal as an `audit_events` row `gate.refused` (source
  `litellm-admin`, method, path without query), in the request's transaction; the Health page reads it.

### D13. Help lives in the docs, not in the product
- **What:** no in-app explainers ("About this page" boxes) and no tour page. Each plugin page keeps a one-line
  subtitle; the documentation site explains every page, with screenshots, under Admins > The KeyConnect plugin.
- **Docs site:** MkDocs Material over the existing `docs/` Markdown (readable on GitHub as-is), built with
  `uv run mkdocs build --strict`, served locally with `uv run mkdocs serve`. Contributor material (research, build
  logs, AGENTS.md) is excluded from the site.
- **LiteLLM:** one page explains who owns what, what AI Gateway still does, and links LiteLLM's own docs for the parts
  LiteLLM owns (logs, guardrails, MCP, config), with a warning on LiteLLM pages that KeyConnect manages instead.
- **Docs stay current (deterministic gates + a fast agent):** `tests/release/test_docs_site.py` (CI `release` job)
  fails on a non-strict build, a page outside the nav, unrendered Markdown in the built HTML (the `- [x]` checklist
  shipped as literal text before `pymdownx.tasklist` was on), broken images or internal links, and em-dashes.
  `ops/docs-impact.py` maps changed sources to the pages that describe them through a fixed prefix table and exits
  1 when a mapped page was not edited. Judging whether prose is still true is not deterministic, so the `docs-sync`
  subagent (`@fast` role) reads the diff and specs and edits the pages; root AGENTS.md requires it before commit.
  Rejected: an LLM step in CI (non-deterministic, needs keys); docs-impact as a hard CI gate (a mapped source can
  change without changing behavior, so it would block honest commits; it is the agent's input and a local gate).

### D14. The admin site opens in KeyConnect the first time
- **What:** a first visit to `https://gateway.<domain>/` lands in the KeyConnect workspace; afterwards LiteLLM's own
  remembered choice wins, so an admin who prefers AI Gateway keeps it. Nothing is hidden.
- **How:** LiteLLM keeps the workspace in `localStorage["litellm_plugin_mode"]` (default `ai-gateway`, read once on
  load; spike S1). `/` gets LiteLLM's `ROOT_REDIRECT_URL=/kc-plugin/start` (with `DOCS_URL=/docs`, since the redirect
  only applies when Swagger is not on `/`). The start page, served by keyconnect-api on the same origin, sets the key
  to `keyconnect` only when it is unset, then `location.replace("/ui/")`. The admin gate's sign-in returns to `/`,
  so signing in lands there too. Blocked storage: LiteLLM opens AI Gateway as before.
- **Rejected:** an edge redirect (every edge would need it; D11 keeps admin-host policy out of edges); always forcing
  KeyConnect (the user chose first-visit only); patching LiteLLM's bundle (no fork).
- **Risk:** the key is LiteLLM-internal. The conformance suite checks that a first visit to `/` shows the plugin frame,
  so a rename fails the LiteLLM update PR instead of silently opening AI Gateway.

### D15. Spare order: people tried first, then one sorting strategy
- **What:** the spare-order editor has two parts. **Try first** lists people whose shared accounts go first, in the
  admin's order (for someone who wants their tokens used, for example before a holiday). **Sort the accounts by** is
  one choice: Expiring tokens first (default), Most room left first, or Custom (the sort-key builder). Both admin sites
  used the same editor and a live preview (since D16, only the group admin edits the order). Each person tried first shows what they share,
  and the preview says when someone tried first was skipped and why.
- **Why not manual reordering of accounts:** accounts are connected, paused and removed all the time, so a hand-made
  list of accounts goes stale and silently misorders new ones. Ranking people, and sorting everything else by a rule,
  stays correct as accounts change. Named strategies first and the builder behind "Custom" keep the common choice to
  one click (Hick's law, progressive disclosure); LiteLLM's own `routing_strategy` setting works the same way.
- **Why "Try first" is people, not accounts:** the need is "use Ben's tokens first", which should cover any account
  Ben shares, including one he connects tomorrow.
- **Storage unchanged:** "Try first" is the existing `owner` rank key at the front of `spareOrder`; a strategy is its
  key list. The gate, the schema, validation and the allowed-keys switch (`owner` = "Try first (people)") stay as they
  are, so routing code is untouched.
- **Mock loop:** `mockups/admin-surfaces/score/score-order.cjs` scores the editor and the realm Groups page (axe WCAG-AA gate
  plus a 19-item rubric citing Nielsen heuristics, Hick's law and progressive disclosure) at 375/768/1440 in light and
  dark: 228/228, gate pass.

- **Built (stream D):** the order logic is `keyconnect_plugin/spare_order.py` (pure): `parts`/`join` (Try first +
  strategy), `sentence` (words, never key ids: audit rows and the Groups page), `preview` (who answers, people tried
  first who were skipped with the routing reason, people tried first who share nothing, the next accounts) over
  `routing.explain` with the edited order; validation `identity/rules.validate_order`. Stream A builds the page.

### D16. Realm admin plugin: nine settings and action pages (spike S3)
- **What:** Setup (Groups, Models, Providers), People and access (People, Keys), Operations (Accounts, Requests,
  Health, Audit log), plus a Usage link. Supersedes the page list in D12. Removed: "Who answers?" (users found it
  unclear; support needs the real past request, so Requests replaces it), the spare-order editor in the plugin (the
  group admin owns the order; the realm admin keeps the allowed options and a reset), the read-only People table
  (now a person drawer with "Revoke all keys" and "Pause all accounts"), Model catalog, Gateway health, Drift and
  alerts, Gifts and asks and the Usage page (folded into Models, Health, Accounts and a link).
- **Why:** four parallel analyses (`docs/research/spikes/s3-admin-scope/`): LiteLLM features (30 use cases), KeyConnect
  specs (31 use cases), the realm/group split, and 29 real-life scenarios. Every scenario maps to one page; the gaps
  they found (person view, provider outage, versions, request search) are now covered.
- **Router settings stay in git**, shown read-only on Health: retries, timeouts, cooldowns and cache are deliberate
  values tied to KeyConnect's ledger and signature rules, and git review keeps them consistent.
- **Provider pause is new** (spec: Providers page): a paused provider gets no new requests and its ongoing
  conversations move with their signatures, the same as pausing each of its accounts.
- **Visual loop:** every page captured inside the real LiteLLM at 1024 and 1384 px, light and dark; a script measures
  overflow, clipped text, overlaps and axe WCAG-AA; vision-role reviewers read the screenshots each round. Nine rounds,
  ending with no measured defects and every page signed off.

### D17. Invite links: a thin KeyConnect table
- **What:** `invite_links(id, group_id, token_hash, created_by, created_at, expires_at, max_uses, uses, revoked_at)`.
  `used_by` names who used a one-person link. Create, list and revoke for the group admin (own group) and realm admin (any group); `/join/<token>` page; accept
  reuses D4. New people sign up on Keycloak's page and are joined on return (D5); nothing is created in
  Keycloak by KeyConnect.
- **Why not reuse:** LiteLLM `/invitation/new` creates a LiteLLM user with a password (forbidden by identity: members
  are not LiteLLM users), one person per link, fixed 7 days. Keycloak Organizations invites are per email and join an
  organization, not our groups. Keycloak registration is on (membership), which is safe because an account without a
  KeyConnect membership has no access.
- **Security** (`review/security-v3.md`): 256-bit `secrets.token_urlsafe(32)`, only SHA-256 stored and looked up (no
  timing compare), atomic `UPDATE ... WHERE not revoked and not expired and uses < max_uses RETURNING` in the
  membership transaction, one generic 404, per-IP and per-user rate limits, no return URL (pending join kept server
  side during sign-in), token removed from the address bar, never logged, link id in the audit.
- **Lifetime:** realm maximum `inviteLinkMaxDays` (1, 7, 14 or 30 days; default 7), set by a realm admin on the plugin's
  Groups page (the user asked for the global admin to set it; a realm-wide value, so not per group). Every admin picks
  1 hour, 1 day, 7, 14 or 30 days, cut at the maximum, and 1, 5, 10, 25, 50 or unlimited uses (one rule for both
  admin types, as in both approved mocks).

### D18. Providers shared with all groups
- **What:** an API-key account with no owner and `kc_shared_all: true`; teams get it through their explicit model
  allow-list built by `teams.py` on each sync (never a wildcard). Routing tries it after own accounts and spare tokens.
  Per-group cap = a share of its weekly budget, enforced by the same ledger as gifts.
- **Not for subscription logins (replaced by D30):** a personal plan used by a whole company breaks provider terms.
- **Drift:** edits to the deployment in LiteLLM's UI are reverted by reconcile (deployments.py), as for any account.
- **Built (stream E):** migration `0021e` (`accounts.shared_all`, `shared_caps` JSONB, `key_end`; the 0013d CHECK
  becomes owner OR group OR shared_all; `0022e` unused). Row: `owner_id` and `group_id` NULL, `managed_by` = the realm
  admin who connected it (stream D's pattern), deployment `kc_shared_all: true` (reconcile restores it).
  `accounts/shared.py`: `connect` (realm admins only, 403; a login provider 422 "Subscription logins can't be shared
  with all groups"; dollar plans only, so the cap is a share of a weekly budget; then `logins.connect_api_key` with
  its one-call check, endpoint policy and duplicate 409), `set_caps` (audited `account.shared_caps`).
- **Name (user sign-off, mock review):** the dialog's optional Name after Provider (`label` on
  `POST /kc-plugin/api/accounts/shared`) follows `accounts/naming.py` like any account name: trimmed 1-40 characters,
  unique regardless of case in the shared providers' name space (owner and group NULL), "You already have an account
  named '…'." (409) on a duplicate. Empty or blank = "<Provider> (shared)", numbered when taken ("DeepSeek (shared)
  2"). The list and the drawer show it. "Each group may use" stays, hint "An even split by default. Change it per
  group in the provider's caps later."
- **Explicit team allow-list, as built:** account deployments are one wildcard per provider prefix (`deepseek/*`),
  so a LiteLLM team `models` list cannot tell one DeepSeek account from another; group isolation is the routing
  strategy's job (gateway-runtime "One routing locus"). The explicit per-team list is therefore KeyConnect's per-group
  account set in redis-kc: `shared.mirror_caps` lists the shared account by name in each live group's
  `kc:group:<g>:accounts` with that group's cap in `kc:acct:<id>:caps` (never a wildcard), and drops it from deleted
  groups. It runs after a connect, a cap change, `Sync.converge_group` (group create, rename, delete) and the redis-kc
  rehydrate. A group that is not listed, or has cap 0, is not served (404 when nothing else serves the model).
- **Caps:** `shared_caps` maps a group id (or `*` = every group without its own) to a whole percent 0..100 of the
  weekly budget; none = an even split (100 / live groups, 2 decimals). The plugin's dialog sends `group_cap_pct`
  (None = even, 50, 100 -> `*`); `PUT /kc-plugin/api/accounts/{id}/caps` sets one group. The plugin shows the key's
  last 4 characters only (`key_end`, stored at connect only for keys of 12+ characters). No account has a base-URL
  edit, so "Changing the base URL requires the key again" holds by construction (a new URL = a new connect).
- **Routing, as built:** after the caller's whole queue (also when the member moved the spare tokens first), never in
  degraded mode: `routing._try_shared` picks the shared account with the most room under the group's cap, lane
  `shared:<group>`, event source `shared`. Gate `quota.shared_may`: group 7-day spend + the group's in-flight holds on
  that lane + the reservation <= weekly budget x cap, and the account keeps room for twice the reservation overall.
  The same ledger as gifts: `kc_settle` records a `shared:` lane in `kc:sharedspend:<acct>:<group>` (and the actual
  cost replaces it there), `kc_view` returns the caller group's cap, spend and oldest entry. At the cap the 429 carries
  `Retry-After` = when the group's oldest spend of the week drops out. A pinned conversation on it is re-checked as a
  shared lane (not sticky).

### D19. Passkeys only
- **Why:** a user complained about scanning QR codes to sign in. The QR code is the browser's cross-device passkey flow
  (or an authenticator app enrolment); both are avoidable.
- **What (first version, superseded by "Revised after review" below):** TOTP removed: the `auth-otp-form` steps go from the realm flows, level 2 = passkey with user verification.
  Admins without a passkey get "Add a passkey" (`webauthn-register-passwordless`) before the gate opens. Passkeys from
  password managers (KeePassXC, 1Password, iCloud, Google) work because the policy does not restrict authenticator
  attachment. After a cross-device sign-in, the web client offers a passkey on this computer once.
- **Recovery (superseded by D5: the operator's `jobs admin-password`):** "Forgot password?" by email, then "Add a passkey". No recovery codes (they would be a second secret to
  keep).
- **Trade-off:** members may still use a password alone (level 1); a password is phishable, but members cannot reach
  admin hosts. Making passkeys mandatory for members is one realm switch later.

- **Revised after review (supersedes the passkey-only part):** users found passkey-plus-code too complicated and the
  code was asked on every admin sign-in (level 2 `loa-max-age` = 0). Now: one check signs anyone in (passkey or
  password); members never get a second check; admins get a TOTP code or a passkey, asked once per user per
  `KEYCONNECT_ADMIN_CHECK_DAYS` (default 30). A deploy setting, not a plugin setting, because keyconnect-api has no
  right to change the Keycloak realm and should not get one. Keycloak's level-of-authentication max age lives only
  within one SSO session, so the 30 days are kept by KeyConnect (`users.second_check_at`, written on each `acr` 2 gate
  sign-in); the gate asks Keycloak for level 2 only when that record is older than the period.
- **Recovery trade-off:** a lost second check is reset by the operator on the server (`jobs admin-password --lost-second-check`, audited).
  No mailbox can reach the admin host. The TOTP issuer names the install so one authenticator
  app holds several KeyConnect installs.

- **Implementation (task 8.3):**
  - The gate cannot know the user before Keycloak answers. A signed hint cookie on the admin host
    (`__Host-kc-gate-who`, HMAC of the admin id, 180 days, names no secret) lets the gate's OIDC start send
    `acr_values=mfa` when that admin's record is due and `pwd` otherwise. A browser without the hint asks for `pwd`;
    the callback then steps up once with `mfa` when the record is due (inside the same Keycloak session, so only the
    code or the passkey is asked), and a second miss is 403. `/internal/authz` re-checks a level-1 gate session
    against the record on every request.
  - Keycloak runs every level a user has credentials for when no `acr` is requested (a member with an authenticator
    app got a code): all sign-in clients carry `default.acr.values` = `pwd`, and level 1 has no code sub-flow.
  - Keycloak asks for the code before registering a credential for a user who has an authenticator app, so the
    automatic "Add a passkey" offer is skipped for such users (kc-sessions credential read); the menu entry stays.
  - A passkey admin in a browser without the hint may be asked to touch the passkey once more (Keycloak's level-2
    "done" condition sees only the current authentication). Accepted: no password and no code; with the hint (any
    browser used before) one touch.
  - Recovery notice: after each level-2 gate sign-in KeyConnect reads the admin's Keycloak credentials (kc-sessions,
    view-users); an OTP or passkey created after the previous record (or within 12 h when none) is emailed to every
    other active realm admin and audited `second_check.set_up`. Mail goes through `keyconnect_api/mail.py` (one
    interface with the group-admin invites, D5); without a mail server it is audited and logged. Keycloak or mail
    failures never block the sign-in.

### D25. Every reported issue gets an end-to-end test first
- **Why:** the UI bugs found in review (rows that only opened on the name, drawers re-animating and re-opening on
  every update, notifications for visible edits, a highlighted row melding with its card, scroll bars in the tab strip)
  had no test, so fixes regressed. The user asked for e2e tests on every admin page.
- **What:** TDD for UI: a Playwright test reproduces the issue and fails before the fix; page-wide invariants run after
  every state. One suite (`tests/e2e/admin-mock.spec.ts`) runs on the static mock and on the built pages. The first-run
  setup is tested end to end and counts clicks (at most 4 besides typing), so setup stays a few buttons.

### D20. Plugin pages after the v3 review
- Accounts and Providers merged into one page grouped by provider; each account shows its binding limit or, when pay
  per token, price per 1M tokens and spend this week.
- Health is one list of checks (Healthy / Issue, issues first and expanded) with diagnostics limited to status codes,
  latency, times and a correlation id; checks run in the background every 30 s; no banners.
- Audit log is the standard table for every list page; columns follow the OWASP Logging Cheat Sheet (when, who, source,
  action, object, outcome, before, after).
- The plugin accepts LiteLLM's claim only from its parent with the configured origin and renders every value as text.

### D21. Realm admins manage people and groups in the plugin (after keyconnect-owns-membership)
- **Groups page:** "New group", rename and delete (with a confirmation naming members and accounts) next to the
  group list; everything else unchanged.
- **People page:** lists members only (no waiting list), and "Add people" adds one person with email and a temporary
  password (Keycloak user via `kc-sessions`' `manage-users`, `temporary: true`) or makes an invite link for any group;
  the drawer's "Set a temporary password" recovers a lost one. A fresh install's Groups page is one "Create the first
  group" step that also sets the admin's home group. The
  drawer gains home group, ask-only
  groups, roles (admin, group admin) and "Suspend"/"Restore", each confirmed with its effects. These call the
  membership service; nothing else goes to Keycloak.
- **Temporary passwords are guarded:** setting one for another realm admin is refused (they recover through "Forgot
  password?"); the person gets an email "An admin set a new password for your KeyConnect account" when mail is
  configured; the action needs a gate session younger than 15 minutes (fresh sign-in) and is audited.
- **Group admins:** "Add person" invites by email (D5); invite links (D17); no user creation.

### D22. Desktop app v4: movable spare tokens, settings that save themselves, recent asks first
- **Spare tokens movable.** The group's spare tokens become a normal queue item: members may move them (for example to
  use the group's leftovers before their own subscription). `spareMovable` in the group's sharing rules, default true,
  lets a realm admin turn it off per group; turning it off moves the spare tokens back to the end of every stored queue,
  so routing never depends on an order the group no longer allows. The routing code already walks the queue in order;
  only the queue validation (spare last) and the reorder route change.
- **No Save buttons in the app.** Every control saves on its own: switches and sliders on release, text fields on Enter
  or blur (device name also after 1 s idle). Feedback is a quiet "Saved" next to the control, never a toast. A failure
  restores the stored value and says why next to it. The existing per-field routes are used; the account sharing route
  accepts partial updates. Why: users expected changes to stick and lost them on closing the popover.
- **Recent asks first.** "Ask someone in <group>" and the picker sort by the user's latest ask on each account (newest
  first), then the rest by most room left. The server's askable list carries `last_asked_at` for the caller.
- **Device name field** shows the current label as text on the normal field background; a greyed placeholder read as
  disabled.
- **Built (stream D):** a new gift joins just before the spare tokens when they are last, else at the end of the queue
  (share-requests "Your queue" modified). Turning `spareMovable` off runs inside the rules write's clamp step
  (`sharing.apply_bounds` -> `queue.spare_last`), so it commits with the rules; one `queue.spare_last` audit row. The
  queue answer carries `spare_movable`; a refused move (400/409) reloads the server's order. The saved-state mark is
  painted without a re-render, so a field being typed in keeps its focus. The askable list is sorted by the server too
  (latest ask, then room) so every client agrees.

### D23. pi package: browser sign-in through a device code that creates a named API key
- **What:** `/login keyconnect` offers "Sign in with the browser" (default) or "Paste an API key". The browser way is
  an OAuth-style device flow on keyconnect-api: `POST /api/device/start` → user code + `https://<domain>/device`;
  the user signs in on the web as usual and approves "pi on <device>"; `POST /api/device/poll` returns, once, a normal
  API key (a LiteLLM team key with `kc_user`, identity "API keys are LiteLLM team keys bound to one user").
- **Why a key and not tokens:** the model API (`/v1/*`, LiteLLM) accepts only API keys; a Keycloak access token would
  need a new auth path through the gateway and refresh handling in the package. A named key keeps the gateway and the
  package's credential (`<server>|<key>`, never refreshed) unchanged, shows up on the API access page and can be
  revoked there like any key.
- **pi-agent-dashboard contract:** the dashboard runs a package provider's login itself (provider-auth-server "Package
  provider sign-in start") and renders only `select`, `text`, `secret`, `manual_code` and `device_code` steps, opening
  only `https:` links. The login therefore uses only `onSelect`, `onPrompt`, `onDeviceCode`, `onProgress` and `signal`,
  opens no browser and no local listener itself, and returns one credential. So the same code works in pi's `/login`,
  in the dashboard UI and in a headless terminal, with no KeyConnect code in the dashboard.
- **Rejected:** an authorization-code flow with a loopback listener (breaks the package's "no local listener" rule and
  headless use); Keycloak's own device grant (the result would be Keycloak tokens, see above).
- **Security:** user codes are short-lived (10 min), single-use, rate-limited per address and stored hashed; the
  approval page needs the normal web session and shows tool and device name; the key is returned once; every grant is
  audited (security-hardening).

- **Implementation (tasks 9.6, 9.7):** `device_grants` keeps HMACs of the device code and the user code (8 letters
  without vowels, `XXXX-XXXX`), the tool and device name, the start address and the status. Public routes
  `/api/device/start|poll` are limited per address; the approval routes (`/api/web/device/lookup|approve|deny`) are
  browser-class writes with CSRF, the code only in the body, 10 wrong codes per minute per address. The key is issued
  on the first poll after the approval through the API access page's key path (`issue_key`, audited `key.create`
  source `device`): no secret is kept between approval and poll, the row turns `used` before the key exists, and an
  abandoned approval creates nothing. The pi package shows only `<server>/device` addresses, polls at the server's
  interval (at least 1 s, doubling on 429) and stops at once on abort. It registers `$KEYCONNECT_API_KEY` only when
  a KeyConnect variable is set: an `apiKey` also gives pi and the dashboard a generic "API key" sign-in that stores a
  key without the server address.

### D24. Group accounts managed by admins
- **What:** an account owned by a group, not a person (`owner = null`, `kc_group`, `kc_managed: true`), connected by
  a group admin for their group or by a realm admin for any group. It joins the group's spare tokens only (no personal
  queue), with a group limit of 100% by default, so a team key can be used in full inside its group.
- **Who keeps it alive:** every admin of the group gets the expiry ladder notifications and can sign it in again;
  members see it but cannot change it. Writes go through the same account routes with the group scope check.
- **Login from the web:** the web client cannot catch a provider's loopback redirect, so it uses the device code where
  the provider offers one and otherwise "paste the address you end up on"; admins can also use the desktop app.
- **Risk accepted by the user:** subscription logins as group accounts may break the provider's terms (one personal
  plan used by many). The admin confirms a warning first, the deploy guide states it, and "shared with all groups"
  is for realm admins only (D18; sign-ins too since D30).
- **Difference to D18:** D18 = one company key for all groups with a per-group cap; D24 = one account for one group,
  up to 100% of it.
- **Built (stream D):** storage `accounts.owner_id` NULL + `group_id` (check) + `managed_by` (migration 0013d); the
  deployment gets `kc_owner: ""` and `kc_managed: true`, redis-kc `owner: ""`. `accounts/scope.py` decides: a personal
  account stays its owner's (404 to others), a group account its group admins' and realm admins' (403 to others).
- **Plugin (task 9.10, user decision):** Accounts and providers lists a group account as "Group account · <group> ·
  managed by <name>" ("Shared with all groups" stays for D18 providers only); realm admins pause, resume and
  disconnect it there (`DELETE /kc-plugin/api/accounts/{id}`, personal 404), since 8.26 also shared providers.
  Connecting one stays the group admin's job in the web client; the plugin has no add button for it.
  Group accounts are never clamped by the owners' bounds (limit 10..100), never askable, never an own queue item, and
  not listed in the desktop app's spare-tokens contents (they have no owner to show; the web lists them with "Managed
  by"). A group admin's pause sets `paused` with `paused_by: keyconnect` (the reconcile keeps it; a realm admin's
  disable in LiteLLM wins). The admin routes (stream A) call `accounts/groupaccounts.py`; the audit source travels on
  `scope.Actor.source` ("web (group admin)").
- **Web routes (stream F):** `routes/web/groupaccounts.py` (`/api/web/group/accounts*`, `/api/web/group/providers`,
  `/api/web/group/logins*`) builds the actor for the home group only (`is_admin=False`); the browser signs in with a
  device code where the provider has one (`login: device`, or a browser login with a device-code fallback), else the
  authorize link and the pasted address. A new subscription login needs `terms_confirmed`. The plugin's "group
  account" option for any group is not built yet, and the plugin lists an account without owner as "Shared with all
  groups" (to fix with it).

### D26. Plugin implementation choices (stream B)
- **Plugin session:** an opaque token in the `kc-plugin` cookie (host-only, `Path=/kc-plugin/`, HttpOnly,
  SameSite=Strict), stored hashed in redis-kc, bound to the gate session id and living no longer than it; the CSRF token
  is an HMAC of the gate session id with the server's session secret, returned in the `plugin-auth` body (first an HMAC
  of the plugin token: a second tab replaced the cookie and the first tab's saves failed). As strong as before: another
  site can neither read the body nor send the custom header, the token needs the claim exchange, and a new sign-in, another
  person or another browser has another token; the website's token is derived from its session the same way. Writes are limited to 60 per admin per minute (bucket
  `plugin`).
- **Rules compare token:** a hash of the stored rules (D6); a save or order reset over someone else's change gets 409.
  The clamp preview and the save use `sharing.clamp.plan_clamps` (D10).
- **Pause = admin disable:** the plugin writes the row state, the deployment's `kc_status` (in the same transaction; a
  failed LiteLLM write changes nothing, else reconcile would read the live `active` as an admin re-enable) and the
  redis-kc copy. A provider pause pauses each of its accounts (no provider flag: an account connected later is not
  paused).
- **Short names:** stored in the `settings` row `plugin.short_names`, mirrored to `kc:cfg:short_names`; the gateway's
  pre-call hook maps them before bare-id resolution. A short name keeps its provider.
- **Health:** one replica probes every 30 s under a redis lock and stores the results in redis-kc; the page reads them.
- **Temporary passwords:** "Sign in again" is `/api/web/auth/gate/login?fresh=1` (Keycloak `max_age=0`); the gate
  session's `auth_time` must be younger than 15 minutes.
- **Salt key on upgrades:** LiteLLM encrypts stored credentials with `LITELLM_SALT_KEY`, falling back to its master
  key; an existing install therefore sets the salt key to the master key's value (`deploy.sh migrate`,
  `ops/dev-env.sh` do it). keyconnect-api gets only `KC_PLUGIN_AUTH_KEY` from `derive.py`.
- **Edge:** `/kc-plugin` and `/kc-plugin/*` go to keyconnect-api behind the gate on the LiteLLM admin host and are 404
  elsewhere in Caddy, Traefik and nginx; `deploy.sh verify` rule `plugin-paths` (12 rules).
- **UI:** the approved mock's page code is kept; `store.js` loads the API into the mock's shapes. The built plugin also
  runs against a fake plugin API in Playwright (`tests/e2e/plugin-fake.ts`), besides the stack L3 inside LiteLLM.
- **Known gap:** request events carry no retry time, so the Requests page shows refusals without "Told to retry in".

### D27. Security review of the group-admin scope checks (task 3.3, stream F)
Reviewed every `/api/web/group*`, `/api/web/invite-links*` and `/api/web/invites*` route against the
security-hardening checklist (authorization per object, input bounds, abuse limits, output safety, audit).
- **Who:** `scope()` resolves the role from KeyConnect's records on every request (`auth.resolve`), never from a token
  claim; no home group, a member, a role removed or a home change all answer 403 at once. A realm admin acts here only
  as the group admin of their own home group: the group account routes build the actor with `is_admin=False`
  (`Actor(uid, False, gid, source)`), so the realm-wide reach of `scope.Actor.of` stays in the plugin. Sound.
- **Which object:** every id-bearing route checks the object's group, not only the caller's: invite withdraw
  (`GroupInvite.group_id`), remove member (`Membership` keyed by `(user, group)`, home member 403), invite-link revoke
  (link group), preview (`user_id` must be a home member, else 404), group accounts (`_account_scope`: another group's
  group account 403 with a refused row naming that group, before any change; a personal or gone account 404 in
  `accounts.groupaccounts`), logins (bound to the admin who started them: another admin's login 404). A body or query
  `group_id` naming another group is 403. Sound; an other group's account id answers 403 rather than 404 (ids are
  random UUIDs, the same choice as D24).
- **Abuse:** writes count against `ga_invite`/`ga_write`, lookups against `ga_write`, logins also against the 3
  pending logins per user. **Finding, fixed:** every refused attempt wrote an audit row before any limit, so a member
  could grow the audit table without bound. Now at most 30 refused rows per user per hour (`ga_refused`); later
  attempts are still 403, without a row (`test_refused_rows_are_capped_per_user`).
- **Output:** the page renders the provider's sign-in addresses as links. **Finding, fixed:** a device-code
  `verification_uri` came from the provider's answer unchecked, so a `javascript:` or plain http address could become a
  link. The group login routes now pass only `https://` addresses (`_https`), and the page shows "The provider sent no
  safe sign-in page" instead of a link (`test_login_links_are_https_only`, L3 "never a link"). Names, emails and
  labels are text only (`html` escapes them); no credential, provider email or link token reaches a group admin.
- **Input:** request bodies refuse unknown fields (`StrictBody`), lengths are bounded, `limit_pct` 10..100 in steps
  of 5, spare orders go through `identity.rules.validate_order`; the pasted address is parsed for `code`/`state` only
  (the state hash must match; the server never fetches it). CSRF on every state change (`web_csrf`).
- **Left as is:** the `api` per-user limit bounds reads; the device-code `verification_uri` of the desktop app's own
  login is not filtered on the server (the app opens it in the system browser; out of this review's scope).

### D28. Models page at scale, model details and connection settings (user review on staging)

The user reviewed the Models page on staging (one flat table, 15+ `anthropic/claude-*` rows) and asked for provider
sections, a page that holds hundreds of models, LiteLLM's model data per model, and editable LiteLLM connection
settings. A second note: "Short names" and "Prices and limits" sat under the table, where nobody scrolls.

**Findings (pinned LiteLLM 1.109.1, `litellm` package paths; KeyConnect paths from the repo root):**
- One wildcard deployment per account (`<modelPrefix>/*`, `accounts/deployments.py` `new_body`), and a Copilot
  account serves several model families through one deployment. A deployment can therefore carry route-wide values
  only, never per-model ones (gateway-runtime "New models usable within the hour" keeps the wildcard).
- Per-deployment parameters LiteLLM accepts: `GenericLiteLLMParams` (`types/router.py:582-692`: `timeout`,
  `stream_timeout`, `max_retries`, `drop_params`, `organization`, `tpm`/`rpm`, `max_budget`, `tags`, `mock_response`,
  `merge_reasoning_content_in_choices`, `thought_signature_in_tool_call_id`, `use_in_pass_through`,
  `configurable_clientside_auth_params`, ...), credentials and endpoints in `CredentialLiteLLMParams`
  (`types/router.py:399-491`: `api_key`, `api_base`, `api_version`, AWS, Vertex, Azure, federation), routing options in
  `DeploymentOptions` (`types/litellm_params.py:187-204`: `weight`, `order`, `max_parallel_requests`, ...). `extra_headers`
  is not a declared field; it passes through `extra="allow"` (`types/router.py:647`) and reaches the provider call.
- Timeout precedence: the request's `timeout`/`stream_timeout` first, then the deployment's, then `router_settings`
  (`router_python_core.py:5532-5556` `_get_stream_timeout`, `_get_non_stream_timeout`). The router resolves them
  while building the call (`router_python_core.py:5430-5474`), before `async_pre_call_deployment_hook`.
- Call kwargs are `{**deployment litellm_params, ..., **request kwargs}` (`router_python_core.py:3544-3552`):
  a request-level `extra_headers` replaces the deployment's dict. `async_pre_call_deployment_hook` sees the final call
  kwargs (`utils.py:1772-1797`, called at `utils.py:2332`).
- `/model/update` merges: stored params are updated with the non-None patch values, every value encrypted with the
  salt key (`proxy/management_endpoints/model_management_endpoints.py:1427-1447`); a key cannot be removed with null.
  `/model/info` drops `api_key`, `client_secret`, Vertex and AWS keys and masks values whose names look sensitive
  (`proxy/common_utils/openai_endpoint_utils.py:18-50`).
- KeyConnect today: reconcile restores `model_info.kc_*` only (`litellm_admin/deployments.py` `_restore`). A hand edit
  of `litellm_params` on LiteLLM's Models page (the gate lets `/model/update` through for the admin pause,
  `security/gate.py` `WRITE_EXCEPTIONS`) stays until the deployment is recreated, although the gate's comment says
  reconcile puts it back. Gateway values live in git: `num_retries: 1`, `timeout: 600`, `stream_timeout: 120`,
  `drop_params: false`, `disable_cooldowns: true` (`ops/litellm/config.yaml`), the 600 s stream cap in the plugin
  (`hooks.STREAM_TOTAL_S`). KeyConnect sets headers itself: the provider definition's `extraHeaders` (Copilot), Claude
  Code compat (`user-agent`, `x-app`, `anthropic-beta`), and forwards the client's headers
  (`forward_client_headers_to_llm_api`). Claude subscriptions carry no added headers (gateway-runtime "Claude requests
  carry no added client identity").
- What LiteLLM knows per model is KeyConnect's served map (`catalog/served.py` `lookup`, LiteLLM cost-map shape:
  `max_input_tokens`, `max_output_tokens`, `input_cost_per_token`, `output_cost_per_token`,
  `cache_read_input_token_cost`, `supports_vision`, `supports_function_calling`, `supports_reasoning`,
  `supports_prompt_caching`, `supports_pdf_input`, `mode`, `litellm_provider`), served to LiteLLM as its cost map.

**Page (mock `mockups/admin-surfaces`, Models):**
- **Provider sections** by model maker (Anthropic, OpenAI, Google, Mistral, DeepSeek, Z.ai): the served map's
  `litellm_provider`, else the family of the account that serves it (alias entries such as `anthropic/glm-4.6` list
  under Z.ai). Each section header: name, model count, groups that can use any of its models, routes that serve it.
  Same collapsible panel as Accounts and providers (one pattern, Nielsen H4 consistency).
- **Scale:** Search first (model id, short name), Provider and Group selects, a "Showing N of M" count (ui-contract
  toolbars). Sections start collapsed when more than 30 models are listed, open below that (progressive disclosure,
  NN/g; Hick's law: 6 section choices instead of 120 rows). A search or filter opens the sections with matches and hides
  the rest. Dated snapshots (`<alias>-YYYYMMDD` or `-YYYY-MM-DD` when the alias is listed too) fold under their alias
  as "N dated versions" (Gestalt common region), so 120 ids show as about 90 rows, 6 headers when collapsed. No paging
  or infinite scroll: search beats paging for a known item (NN/g "Infinite scrolling is not for every website").
- **Short names and prices above the list** (second note): "Add short name" is the page's primary action in the
  header, opening a dialog (Short name, Points to); a tab pair "Models (N)" / "Short names (N)" sits above the list;
  each short name also shows as a chip on its model's row and in its drawer, with "Add short name" there. "Prices
  and limits" is a one-line status under the title ("Prices and limits from models.dev, updated 16 Dec 09:00, 214
  models"). Nielsen H1 (visibility of system status), H6 (recognition rather than recall); Fitts's law and scroll
  depth (NN/g "Scrolling and attention": attention drops below the fold). An e2e check holds these above the fold
  at 1440x900 and 375x812 with 120 models.
- **Model drawer** (the same drawer as People and accounts; row click opens it, admin-plugin "Admin pages stay quiet"):
  short names, limits and prices (context, max output, input/output/cache read per 1M tokens), what it can do (Vision,
  Tools, Reasoning, Prompt caching, PDF input; Yes/No as text and icon), dated versions, served by (routes with their
  account count and groups, the route's endpoint host; never keys or owners' emails), connection settings.

**Connection settings: what is editable, where it lives, how it is applied:**
- **Model scope (any model, its dated versions inherit):** `timeout` (whole answer, 30..600 s) and `stream_timeout`
  (first byte and gap between chunks, 10..600 s, at most `timeout`). Applied by the gateway's pre-call hook as the
  request's `timeout`/`stream_timeout` (request values win, `router_python_core.py:5532-5556`). The hook drops a
  client-sent `timeout`, `stream_timeout` or `request_timeout` first: timeouts belong to KeyConnect (a client's own
  HTTP timeout still applies on its side), which also closes a client raising them past the gateway's.
- **Route scope (a provider definition: Anthropic API, OpenAI API, DeepSeek, Mistral, Claude subscription, ...):**
  `timeout`, `stream_timeout` (same bounds) and, for API-key routes only, extra headers (at most 10; name an RFC 9110
  token up to 64 characters; value 1..1024 visible ASCII, no CR/LF). Written into each of the route's account
  deployments (`litellm_params.timeout`, `stream_timeout`, `extra_headers` = the definition's headers plus the admin's),
  at create, recreate and on save; LiteLLM stores them encrypted. Headers stay on the route because a value (an egress
  token) must only reach that route's host; a model-scope header would follow the model to Copilot or another route.
  Precedence: model, then route, then the gateway default in git.
- **Never editable (shown read-only in the drawer under "Set by KeyConnect", one reason each):** credentials and
  endpoint (`api_key`, `api_base`, `api_version`, `organization`, AWS/Vertex/Azure/federation fields: set at connect,
  a new endpoint would send the key elsewhere, so reconnect instead); retries (`max_retries`, `num_retries`: one gateway
  retry re-invokes KeyConnect's strategy; retries inside one call would hide 429/5xx from the ledger's cooldowns);
  `drop_params`, `merge_reasoning_content_in_choices`, `thought_signature_in_tool_call_id`, `mock_response`, extra
  body or free-form `litellm_params` (drop or rewrite content, breaking no-drop and thinking signatures); `tpm`/`rpm`,
  `weight`, `order`, `max_parallel_requests`, `tags`, budgets (routing and spend are KeyConnect's ledger); prices
  (models.dev, quota "Unknown model price"); `use_in_pass_through`, `configurable_clientside_auth_params`
  (clientside credentials bypass the gate's key checks).
- **Headers never allowed** (case-insensitive): credentials (`authorization`, `proxy-authorization`, `x-api-key`,
  `api-key`, `x-goog-api-key`, `cookie`, `chatgpt-account-id`, `openai-organization`, `openai-project`), transport
  (`host`, `content-length`, `content-type`, `transfer-encoding`, `connection`, `te`, `upgrade`, `keep-alive`,
  `accept-encoding`, `forwarded`, `x-forwarded-*`), the ones KeyConnect or LiteLLM set (`user-agent`, `x-app`,
  `anthropic-beta`, `anthropic-version`, the route definition's `extraHeaders`, `x-kc-*`, `x-keyconnect-*`,
  `x-litellm-*`, `litellm-*`). No headers on subscription routes (Claude, ChatGPT, Copilot, Gemini Code Assist): they
  send what the provider's own app sends.
- **Storage:** `settings` rows `plugin.model_settings` (model id -> timeouts) and `plugin.route_settings` (provider
  id -> timeouts, headers; each header value encrypted with the accounts `KeyRing`, `key_id` kept). Model settings are
  mirrored to redis-kc `kc:cfg:model_settings` (no secrets), re-read by the hook every `COMPAT_TTL_S` like short names.
  Header values are write-only: the API returns names and "set", never values; editing one means typing a new value.
- **Reconcile keeps it:** the desired deployment now includes the route settings. Reconcile compares the
  `litellm_params` KeyConnect writes (`model`, `custom_llm_provider`, `api_base`, `timeout`, `stream_timeout`, header
  names, and header values where `/model/info` shows them unmasked) and puts drift back with one `/model/update`
  (`extra_headers` is replaced whole; a hand-added timeout is set back to the gateway value), audited
  `deployment.restore_params`, source `reconcile`. This also closes today's gap for hand edits of `litellm_params`.
- **Save:** validate, store, commit, then write the route's deployments (a failed write is logged and reconcile
  retries it; the drawer says "Saved. Accounts pick it up within a minute."). Audited `model_settings.set|clear` or
  `route_settings.set|clear`, source "LiteLLM plugin", before/after with timeouts and header names only. Plugin
  writes keep the 60 per minute limit (D26).

**Sign-off (2026-12-18):** the user approved the mock, including headers per route only, reconcile putting the
KeyConnect-written `litellm_params` back, and store-then-write with reconcile retrying. The same review replaced the
person drawer's role checkboxes with the "Can also ask in" tag row ("Add group" / "Add role" with text, realm admin
covers group admin; admin-plugin "Roles and ask-only groups as tag rows").

**Alternatives rejected:** per-model deployments (breaks the wildcard and multiplies writes); all settings in the
pre-call hook (headers would need plaintext secrets in redis-kc and could reach the wrong host); free-form
`litellm_params` JSON (no way to keep the guarantees above); paging the table (hides the item a search finds).

### D29. Admin sign-in failure alert reads Keycloak's stored events
- **Problem (gate run 2026-12-28):** `keyconnect-owns-membership` removed `/internal/keycloak-events`, the only caller
  of `alerts.login_error`. The `gate_login_errors` alert can no longer fire, while web-security "Operator alerts go to a
  configurable webhook" still requires it.
- **Decision (user):** restore the alert; the requirement stays as it is.
- **Source:** the realm already stores `LOGIN_ERROR` events (`eventsEnabled`, `enabledEventTypes`, 30 days). The alert
  tick reads the newest 100 for `kc-gate` through Keycloak's admin API. The redis window counts each event id once, and
  the tick's lock lets one replica do it. Events older than 50 minutes are not read, so an upgrade does not report old
  bursts. Keycloak being down, or the role missing, is logged and only delays the alert.
- **Account:** `kc-sessions` gets the read-only role `view-events`. A service account of its own would need one more
  secret on every install, and `kc-sessions` already holds the stronger `manage-users`.
- **Alternative:** a signed push listener as before. Not preferred: it brings back the SPI jar the membership change
  removed.

### D30. Shared providers: every provider, and sign-ins too (replaces D18's "not for subscription logins")
- **Problem (user review):** the dialog offers a fixed list of 4 API-key providers and no sign-in, while the server offers
  over 100 (`definitions.offered()`).
- **Decision (user):** a realm admin may also share a sign-in with all groups and is responsible for keeping it signed in.
- **Risk kept visible:** one personal plan used by a company may break the provider's terms and get the plan blocked. The
  admin confirms this before each new sign-in, as for group accounts; the audit row names who confirmed.
- **Picker:** search, sign-ins, most used keys, "Show all", "Other (OpenAI-compatible)"; the same tiles as the desktop
  app's Connect sheet. The plugin reads the catalogue from the server.
- **Sign-in:** the group accounts' flow (device code or pasted address). KeyConnect renews; when the provider ends it, every
  realm admin is notified and any of them signs in again.
- **Signed out (user review):** no banner and no own card. shadcn/ui's Toast on every page, over everything and moving
  nothing, for 10 seconds; the red count in the sidebar and the account's red row with "Sign in again" stay. Several
  accounts are one toast with the first 3 names and "Show all N" (the page filtered to them); a later one is told alone.
- **Caps:** a sign-in has no dollar budget, so a cap is a share of the plan's limit windows. `shared_caps` stays percent;
  the router checks it in every window against the group's attributed percent (`kc:attr`, field `shared:<group>`), as
  for gifts. Unknown usage closes the account to all groups. A shared sign-in is tried before a shared pay-per-token key.
- **Told outside the page:** one operator alert and one email per realm admin for all signed-out shared accounts
  (`shared_signed_out`); a new one sends again with the full list. Not yet a desktop notification (8.22).
- **State:** the mock (8.18) is approved and the server (8.19) and the plugin page (8.23) are built.

### D31. One visual system, described in words
- **User feedback:** the sign-in page with the orange key "looks perfect"; the admin pages drifted from it.
- **Later feedback:** the sign-in page itself must not be the guidance; its style is written down as text.
- **Decision:** the project skill `keyconnect-design` describes the style in words and `ui-contract.md` holds the rules; no
  page is the reference. The skill also holds the working loop and turns each piece of feedback into a rule and a check;
  `mockups/admin-surfaces/style.html` shows it live; `tests/release/test_design_system.py` guards tokens and icons.
- **Loop, from published research:** the component map is printed from the code before every page (agents duplicate code
  otherwise, arXiv 2609.35357), one repair per round and the best version is kept (2608.24138, 2604.05839), a separate critic
  judges the screenshots, every interaction is tried in a browser (2411.03292).
- **Assets:** Tabler icons (kept) and LobeHub provider logos, both MIT, as local one-colour SVG sprites (CSP unchanged).
- **Patterns:** from shadcn/ui on Base UI (MIT), which LiteLLM's admin site also uses. Moving our components to it is a
  separate change, decided after a trial.
- **Renamed:** "Accounts and providers" is "Accounts": one line in the sidebar, and the page lists accounts.

### D32. Provider callback through the desktop app instead of pasting the address
- **User feedback:** "Can't we use callback instead of address pasting?"
- **Limit:** we use the providers' own OAuth clients (Claude, Gemini, ChatGPT). They redirect only to `http://localhost:<port>`
  on the person's computer, so no web page and no server address of ours can be the callback.
- **Decision:** the page opens `keyconnect://signin?server=…&login=…`. The desktop app, signed in as the same person, asks
  for confirmation, listens on the provider's port (`loopback.rs`, as for a member's own account) and posts the redirect; the
  page polls the login's state. Used for shared providers and group accounts.
- **Server address (user, 2026-12-29):** `server=` is the server's configured public address (`KEYCONNECT_PUBLIC_URL`, else
  built from `KEYCONNECT_DOMAIN`; `settings.origin`), never taken from the request, DNS or the browser's address. The app
  posts the redirect only to the server it is signed in to; a link naming another one asks to switch first.
- **Fallback:** "Paste the address instead", always visible because a page can't tell whether the app is installed.
- **Unchanged:** device codes for ChatGPT, GitHub Copilot and Kimi, which need neither the app nor pasting.
- **Security:** the link holds no secret; the login is single-use, 10 minutes, bound to the person who started it; the app
  confirms first (login CSRF). Reviewed with 8.22.
- **Built (8.22):** the start answers `app_url` next to `authorize_url`. The app asks `GET /api/app/logins/{id}/page` for the
  provider, account, group and loopback data (403 for someone else's, 404 for the app's own, 409 once used, cancelled or
  expired) and posts to the existing `/redirect`, which reads the person's role again. Cancel on the group page now ends the
  login on the server (`DELETE /api/web/group/logins/{id}`), so a provider page left open connects nothing.
- **Unknown server:** a link to a server the app never used is refused with a note instead of "Switch to …?"; unlike "Open in
  app" there is nothing to finish there. The page opens the link in the top window: LiteLLM's page may limit its frames.
- **One dialog:** `server/web/src/lib/sign-in.jsx` (React) in the plugin and the web client.

### D33. shadcn/ui on Base UI runs under our CSP (spike)
- Dialog, menu, select, collapsible and combobox of `@base-ui/react` 1.10.0 with React 19 and Tailwind 4 were built and run
  with `script-src 'self'; style-src 'self'` in Chromium and Firefox: 0 violations with `CSPProvider disableStyleElements`,
  positions correct. WebKit was not tested. Licences MIT and Apache-2.0. Size about 142 kB gzipped for all five.
- **Trial (8.23):** the Accounts page is a React island in the plugin (`data-island`, `kit.js`); the other pages stay as they
  are. Controls are shadcn/ui on Base UI with Tailwind classes under the `tw:` prefix, no reset and only our tokens as values;
  the page frame (header, panel, table) stays the shared CSS. The shell (sidebar, on a phone a sheet) and the toasts are the
  official shadcn/ui Sidebar and Toast, cut to the parts in use (`plugin/ui/sidebar.jsx`, `toast.jsx`), so own code is not
  written where a maintained component exists (user, after a resize broke the hand-made shell). The plugin's script grows to 170 kB gzipped. Moving the other
  pages is the user's decision after seeing this one.

### D34. A new server is set up from a file, not in the admin site
- **User decision:** settings are seeded when the server is deployed; the admin site gets nothing for it (a mocked "Move server" page was
  refused and removed).
- **What:** `seed.yaml` next to `config.yaml` in `KEYCONNECT_CONFIG_DIR`. The default lies in the image at `/usr/share/keyconnect/seed.yaml`,
  because the operator's folder is mounted over `/etc/keyconnect`. Examples ship `config/seed.yaml` and set `KEYCONNECT_CONFIG_DIR`.
- **Two files, two meanings:** `config.yaml` is read again all the time and always wins; `seed.yaml` counts until the first group exists, then the admin site owns the
  values. In one file nobody could tell which edit has an effect. This is how Keycloak's realm import works (skip when it exists).
- **When:** keyconnect-api start, after the migrations, under a Postgres advisory lock, at each start until the first group exists,
  and only when the file changed since then (`seed.applied` holds its SHA-256), so an unedited first start does no harm. Database part in one transaction through the same services as the admin site (same checks, audit actor `seed`). Shared
  providers follow through the normal connect path, retried until LiteLLM answers.
- **Shape:**
  ```yaml
  version: 1
  inviteLinkMaxDays: 7
  groups:
    - name: platform
      rules: {highestLimit: 70, defaultLimit: 50}   # fields left out take KeyConnect's defaults
  models:
    shortNames: {sonnet: anthropic/claude-sonnet-4-5}
    timeouts: {anthropic/claude-sonnet-4-5: {timeout: 600, streamTimeout: 120}}
  sharedProviders:
    - {provider: deepseek, name: Company DeepSeek, keyFile: deepseek.key, weeklyBudgetUsd: 100}
  ```
- **Not in the file:** people, roles, sign-ins and personal accounts. The first admin comes from `KEYCONNECT_FIRST_ADMIN_EMAIL`. Everything else moves
  with a full copy: the existing encrypted backup plus `.env`, the backup key and the setup folder. That already works and is only undocumented as a move.
- **Not done:** attaching a database file to the image (it would carry secrets and a schema version), and re-applying the file to a running
  server (it would silently undo admins' changes).

### D37. The price of an own server
- **Why:** a model without a catalog price is counted at the catalog's highest price, so two requests to an own server used up a $100 budget. The
  safety net stays; the person who connects the server says what it costs.
- **Where asked:** generated providers with a required API base and no priced chat model of their prefix in the served catalog. Two form fields, so
  every page, the app and `seed.yaml` have them. Stored with the credentials like the API base; `deployments.litellm_params` turns them into
  LiteLLM's `input_cost_per_token` / `output_cost_per_token`, also when reconcile rebuilds a deployment.
- **Counting:** the plugin reads the price from the chosen deployment. It wins over the catalog and over a cost the server reports, for every model
  of the account. Cached tokens cost the input price. A reservation is the caller's usual tokens at this price, because their dollar history may
  still hold estimates. LiteLLM keeps the price under the deployment's id; the plugin ignores those entries when it looks for the highest price.
- **Not built:** changing the price later. No page edits an account's fields; disconnect and connect again.

### D35. People compares people, and "Who answers" shows a list
- **User reports:** "Me" on People only led to "Switch to your group"; the spare order preview looked dead.
- **Decision:** People drops "Me" and uses the group; other tabs keep it. The preview shows the ranked accounts with the facts the order compares, so
  every change of person, model or order is visible. The old one-line answer often stayed the same after a change.

### D36. One table component, fewer pages, numbers that change in place
- **User:** every table needs sorting and filters on its headings ("MUI or similar"), too many tabs, a new date range must change the table seamlessly.
- **Table:** TanStack Table (MIT) in shadcn/ui's Data Table look, already in the bundle for the metrics. MUI was not taken: it brings Material's own look and
  runtime styles, which our CSP (`style-src 'self'`) refuses. `table()` in `components/ui.js` keeps its form; `lib/tables.js` puts the real table in place.
- **Fewer pages:** web client metrics 6 to 4, My group 5 to 3, plugin 8 to 6. Nothing is lost; old addresses lead to the new page.
- **Filters on every page (user):** Models and People, several ticks each, also in the legend and the models table (a click there used to leave only
  one). The rollup histograms hold no person, so speed filtered by people reads the raw rows of the range, as scope "Me" does; the group and time
  index keeps that to one group. Watch it in the performance test (12.8).
- **One chart library (user: Performance like Usage):** the metrics pages draw everything with Recharts in shadcn/ui's look; uPlot and its vendored copy are gone.
- **In place:** `swap()` in `app.js` keeps the page, aborts the request before it, and patches the DOM once the answer is there.

## Open Questions
- **Our own admin agent (later, separate change; admins only).** KeyConnect would expose its admin operations (route
  explainer, account pool, rules, audit) as MCP tools on keyconnect-api, and embed the pi-agent-dashboard chat
  (`?embed=1`, Keycloak-validated sessions) as a plugin page. `chat-embed` is workspace-only, so an iframe is the
  realistic route. Constraints:
  - Realm admins (`keyconnect-admin`) only. Members and group admins never get the agent or its MCP tools.
  - The MCP endpoint lives on the LiteLLM admin host behind the existing admin gate (2FA, seat check), never on the
    main host. The same scope checks, rate limits and audit as the plugin apply to every tool call.
  - Not LiteLLM's MCP gateway (`/mcp`, virtual-key auth): its key is not an admin session, and LiteLLM has no
    pre-call MCP hook for KeyConnect to refuse a call. Not LiteLLM's admin MCP (`/admin`, `LITELLM_ENABLE_ADMIN_MCP`):
    enterprise-only, and it writes KeyConnect-owned data past KeyConnect's checks, like Aria.

- Should resets within N minutes count as equal (`bucketMinutes`)? It can be added as an optional field of the `reset`
  entry without changing the order semantics.
