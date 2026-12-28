# Proposal

## Why

KeyConnect has one admin role, realm-wide, and no admin screens. Sharing rules are hand-edited JSON. Accounts, gifts, the audit log and gate decisions are invisible to admins, and nobody can explain a
`429 keyconnect_no_room`. Groups have no one who can add people or tune their own group, so every membership change
goes through a realm admin. The spare tokens are picked by most headroom, so headroom that resets soon is often lost
unused while accounts with days left get drained.

## What Changes

- **Builds on `keyconnect-owns-membership`** (prerequisite, lands first): Keycloak only signs people in; users, groups,
  memberships, roles and sharing rules are KeyConnect records. The only Keycloak admin calls are the realm admin's
  "Add people" and "Set a temporary password" (create a user, set a temporary password, through `kc-sessions`); group
  admins never create accounts.
- **New group admin role** (`keyconnect-group-admin`, a KeyConnect role), scoped to the holder's home group. Group
  admins can:
  - add people to their group by email invite (they sign up or sign in with that email and join);
  - invite existing users as ask-only members (the user must accept);
  - share invite links for their group (Discord-style: one link, a lifetime up to the realm maximum, an optional
    number of uses, revocable), which also bring in people without an account;
  - remove ask-only members and withdraw invites;
  - set their group's spare-token order and default limit, within bounds the realm admin sets;
  - read their group's accounts, gifts, asks and audit log.

  Group admins cannot change anyone's home group, remove home members, or touch other groups or realm bounds.
- **Spare-token order by reset time by default.** Within the group's spare tokens, the account whose binding window
  resets first is used first, then most headroom, fewest pins, account id. Each group can set its own order from an
  allow-list of sort keys (`reset`, `headroom`, `planType`, `provider`, `capacity`, `owner`). The realm admin sets the
  allow-list per group. Gate rules (limits, gifts, the owner-first rule, isolation) are unchanged. Only the order among
  allowed accounts changes.
- **KeyConnect plugin in the LiteLLM admin site** for realm admins. It uses LiteLLM's own UI plugin mechanism
  (`general_settings.plugins`, an iframe, a short-lived identity claim), with no LiteLLM change. Its pages:
  - Setup: Groups (sharing limits, options the group admin may use, group admins, members; no order editor), Models
    (models, groups that can use each, short names);
  - People and access: People (a drawer per person with "Revoke all keys" and "Pause all accounts"), Keys;
  - Operations: Accounts and providers (one page grouped by provider, quota or price per token, pause an account or
    a whole provider, gifts with "End gift"), Requests (moved and refused requests, searchable), Health (one list of
    checks, each Healthy or Issue, expanding to safe diagnostics; no banners), Audit log (the standard table);
  - a Usage link that opens the web client's metrics with scope "All groups".

  The page set comes from spike S3 (`docs/research/spikes/s3-admin-scope/`): LiteLLM features, KeyConnect specs,
  the realm/group admin split and 29 operational scenarios, merged into the fewest pages that cover every scenario.
- **"My group" section in the web client** for group admins: members, add person, invitations, spare-token order with a
  live preview, group accounts, gifts and asks (read-only), and bounds set by the realm admin (shown locked).
- **Invitations for existing users.** The web client shows the invited user "Join <group> as ask-only?". Accepting
  makes the group the home group when the user has none, else an ask-only membership, in one transaction.
- **Realm admins manage people and groups in the plugin:** create, rename and delete groups; set home groups, ask-only
  groups and roles; suspend and restore people (membership capability of the prerequisite change).
- **Providers shared with all groups.** A realm admin can connect a pay-per-token key (for example a company DeepSeek
  key) for every group. It is tried after a member's own accounts and the group's spare tokens, with a per-group cap.
  A sign-in can be shared too, after the admin confirms the terms warning (D30).
- **Simple sign-in, admins checked once a month.** One check signs anyone in: a passkey (Touch ID, Windows Hello, the
  OS passkey system or a password manager such as KeePassXC) or a password. Members never get a second check or a code.
  Admins confirm a second check (an authenticator code or a passkey) once per 30 days, set by the deploy setting
  `KEYCONNECT_ADMIN_CHECK_DAYS`; the authenticator entry names the install's domain. Reason: users complained about
  scanning QR codes and codes asked on every sign-in.
- **Setup in a few clicks.** The first admin lands on "Welcome to KeyConnect" and creates the first group and person in
  at most 4 clicks, from the browser only.
- **End-to-end test for every page and reported issue, test first** (D25).
- **Desktop app, v4 (proposed):** the group's spare tokens can move in "Your queue" (on by default; a realm admin can
  turn it off per group); every setting saves itself (no Save buttons, a quiet "Saved"); "Ask someone in <group>"
  lists the accounts you asked most recently first; the device name field shows the current name as text.
- **pi package browser sign-in (proposed):** `/login keyconnect` can sign in through the browser with a device code
  instead of a pasted key; the server creates a named API key ("pi on <device>"). It uses only the OAuth login steps
  the pi-agent-dashboard renders (select, prompt, device code), so the dashboard needs no KeyConnect code.
- **Group accounts (proposed):** a group admin connects provider accounts (API key or subscription login) for their
  own group, a realm admin for any group; the group can use them up to 100% through its spare tokens, and every admin
  of the group gets the re-login notifications and can sign them in again. Subscription logins need a confirmed
  provider-terms warning. Only realm admins share a sign-in with all groups (D30).
- **Security review** of these additions (`review/security-v3.md`): token hashing, atomic link use, no return URLs,
  safe health diagnostics, text-only rendering, origin-checked plugin messages; CodeQL added to CI.
- **LiteLLM's built-in Chat is switched off and Aria cannot write KeyConnect data** (Moyai is left unused), and the admin gate refuses writes to KeyConnect-owned
  LiteLLM data on the LiteLLM admin host under any edge (bundled Caddy, Traefik, nginx, an operator's own proxy).
- **Documentation site** (MkDocs Material over `docs/`): install and first-admin steps, guides for members, group
  admins and admins (every plugin page with screenshots), and a LiteLLM page with pointers to LiteLLM's docs. The
  README gains install steps and points into it. No in-app explainers.
- **BREAKING (spec):** "KeyConnect has no admin pages and no admin links" is replaced. Admin pages live in the LiteLLM
  plugin and group-admin pages in the web client. This also resolves the existing conflict with the web client's
  "LiteLLM admin" sidebar link.

## Who does what, and where

Two admin sites, one per role. **Realm admins** (`keyconnect-admin`) work in the KeyConnect plugin inside the LiteLLM
admin site (`gateway.<domain>`). **Group admins** (`keyconnect-group-admin`) work in the web client's "My group"
section. Names, emails and passwords are the person's own, in Keycloak's account pages; everything else is KeyConnect.

**Why two sites**

- Realm admins get the plugin because their work sits next to LiteLLM's own pages (logs, spend, guardrails), and the
  LiteLLM admin host is already behind the admin gate (second factor, seat check). The member web client then carries
  no realm-wide write routes.
- Group admins get the web client because they are members who already use it. Giving them the LiteLLM admin site
  would also give them LiteLLM's `proxy_admin` powers over every group and use one of its 5 seats.

**Settings and actions**

| Setting or action | Realm admin (LiteLLM plugin) | Group admin (web client, My group) | Why |
|---|---|---|---|
| Whose quota is used first (Try first, strategy, custom order) | Sets which options a group may use; can reset a group's order to the default | Sets the group's order, with a live preview | Each group knows its own habits and sets its own. The order only ranks accounts the gate already allows, so it is safe to hand over. The realm admin keeps a reset for a group without an admin. |
| Sharing limits (highest share, per provider, biggest gift, leftover margin, ask expiry) | Sets them per group | Sees them locked ("Set by your admin") | They protect account owners from their own group admin. |
| Default share for new accounts | No | Sets it within the limits | It is the group's habit; the limits cap it. |
| Appoint / remove group admins | Yes | No | Nobody can grant themselves rights. |
| Add a new person | Yes ("Add people": email + temporary password, or an invite link for any group) | Yes, into own group (email invite or invite link; no account creation) | Realm admins create accounts for fast setup; group admins only invite, so account creation stays with the few trusted admins. Day-to-day hiring needs no realm admin. |
| Invite an existing user as ask-only; withdraw; remove ask-only members | No | Yes, for own group | The user must accept; it only grants asking, and removing ends only what the group gave. |
| Create, rename, delete groups; move people between groups; remove home members; suspend | Yes (Groups, People) | No | Realm structure that touches more than one group. |
| Models and short names | Yes | Sees the models the group can use | KeyConnect writes the deployments and aliases; LiteLLM's Models page shows raw rows that must not be edited. |
| Pause a provider for everyone | Yes | No | Outage handling for the whole gateway. |
| Person drawer: revoke all keys, pause all accounts | Yes | No | Leaver or stolen laptop: security actions, one step. |
| Revoke a key | Yes | No | Keys are personal credentials. |
| Pause an account for everyone, end a gift | Yes | No | Incident actions and corrections that override the owner. |
| Moved and refused requests | All groups | No | Answers "why was I refused?" from the real request, not a what-if. |
| Health, versions, router settings, refused LiteLLM edits | Yes (router settings read-only, set in git) | No | Router values are deliberate and reviewed in git; a UI knob would fight KeyConnect's rules. |
| Audit log | Everything | Own group's events | Each admin sees the changes in their scope. |
| Usage | All groups (link to the web client metrics) | Group scope in the web client metrics | One metrics implementation, scoped by role. |

## Capabilities

### New Capabilities
- `group-administration`: covers
  - the group admin role and its scope;
  - adding new users;
  - invitations and consent for existing users;
  - removing ask-only members;
  - invite links;
  - group-level settings (spare-token order, default limit) within realm bounds;
  - the read-only group views.
- `admin-plugin`: covers
  - the KeyConnect plugin registered in the LiteLLM admin site;
  - its identity-claim authentication;
  - the Groups, Models, People, Keys, Accounts and providers, Requests, Health and Audit log pages;
  - realm-admin writes (sharing rules, sort-key allow-list, group admins, pause and resume), each audited.

### Modified Capabilities
- `identity`: the `keyconnect-group-admin` role grants nothing in Keycloak, and moving a group admin ends the role.
- `litellm-admin`: "no admin pages" is replaced by the plugin rule. The group's sharing rules gain `spareOrder` and
  `sortKeys`, with validation.
- `share-requests`: the spare tokens pick accounts by the group's spare order (default: reset time) instead of most
  headroom; members may move the spare tokens in their queue unless the group turns it off (`spareMovable`).
- `edge-route-contract`: the edge passes the real method and path to the gate, and the gate refuses KeyConnect-owned
  LiteLLM writes on the LiteLLM admin host.
- `web-security`: authorization covers the group admin role and the plugin route class, and every group-admin and
  plugin write is audited and rate-limited. One check per sign-in, admins' second check once per period, invite link
  routes, CodeQL in CI.
- `subscription-accounts`: providers shared with all groups (pay-per-token only, capped per group); group accounts
  managed by group or realm admins, up to 100% inside the group, re-login by any admin of the group.
- `release-deployment`: the gate asks realm admins for a second check (passkey, or password plus code) once per period, recorded by KeyConnect.
- `web-frontend`: the sidebar gains a "My group" section for group admins; the two-step code page shows only for a realm
  admin whose second check is due; a `/device` approval page for tool sign-in.
- `desktop-client`: movable spare tokens, settings that save themselves, recent asks first, device name shown as text,
  "Sign in again" on a signed-out account row, last known usage kept on signed-out and stale rows.
- `quota`: account views carry each window's last known percentage and snapshot time (`last_used_pct`, `observed_at`).
- `pi-provider-package`: browser sign-in with a device code that creates a named API key.

## Impact

- **keyconnect-api** (`server/api`):
  - group-admin routes (`/api/web/group/*`);
  - plugin routes (manifest, claim auth, pages API);
  - group-admin and plugin writes through the membership service of `keyconnect-owns-membership`;
  - rules parsing (`identity/rules.py`) for `spareOrder` and `sortKeys`;
  - mirroring the order into `redis-kc`.
- **Gateway plugin** (`server/plugin/.../routing.py`): the spare-token ranking reads the group's order from the
  snapshot. The latency budget is unchanged (sorting a handful of accounts).
- **Web client** (`server/web`): the "My group" section and the invitation card. The plugin UI is a separate Vite
  entry served by keyconnect-api.
- **Ops**:
  - LiteLLM `config.yaml` registers the plugin;
  - new secrets `LITELLM_SALT_KEY` (LiteLLM only) and the derived plugin auth key (keyconnect-api only);
  - the realm export keeps TOTP and passkeys as level 2 for realm admins (one check at level 1 for everyone), with the
    authenticator entry naming the install; KeyConnect records each admin's last second check
    without one (no KeyConnect roles in Keycloak: see the prerequisite change);
  - `.github/workflows/codeql.yml`;
  - the edge serves the plugin UI path on the LiteLLM admin host behind the existing gate.
- **Tests:**
  - L1 for rules, ranking and authorization;
  - L2 for invitations, invite links and membership writes;
  - a conformance test that LiteLLM still lists and proxies the plugin after a LiteLLM bump;
  - L3 for both UIs.
- **Mockups:** `mockups/admin-surfaces/`: `plugin.html`, which runs inside the real LiteLLM UI through `litellm/`, and `group.html`;
  `mockups/desktop-relogin/` (desktop "Sign in again").

## Discipline Skills

`security-hardening`, `doubt-driven-review`, `observability-instrumentation`, `systematic-debugging`
