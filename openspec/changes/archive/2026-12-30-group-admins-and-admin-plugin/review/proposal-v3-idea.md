# Proposed additions (idea under review, not yet in the spec)

Context: KeyConnect = Keycloak (people, groups, sign-in) + unmodified LiteLLM (proxy, router, teams mirrored from
Keycloak groups, virtual keys, one deployment per connected account) + keyconnect-api (Python/FastAPI, Postgres) +
web client (Vite, vanilla JS) + a LiteLLM UI plugin (iframe page inside LiteLLM's admin site, postMessage to the
LiteLLM origin). Realm admins (Keycloak role) manage everything; group admins manage their own group in the web client.
Design and specs: openspec/changes/group-admins-and-admin-plugin/ (design.md D4 = invite accept, D5 = new users),
openspec/specs/ (identity, litellm-admin, web-security, subscription-accounts).

## 1. Discord-style group invite links
- New table `invite_links`: id, group id, token (random), created_by, created_at, expires_at, max_uses (optional),
  uses, revoked_at.
- Who creates: a group admin for their own group; a realm admin for any group (web client and plugin Groups page).
- Lifetime: group admin picks a value up to a realm-wide maximum the realm admin sets (stored as a Keycloak realm/
  group attribute with the other sharing rules).
- Link URL is built from the configured gateway/web base URL (config), never from the request Host header:
  `https://<web-base>/join/<token>`.
- Flow: anonymous GET /join/<token> shows group name and "Sign in or create account" -> Keycloak login/registration
  (Keycloak's own pages, self-registration enabled) -> back to the web client -> POST /api/invite-links/<token>/accept
  with the Keycloak session -> reuse D4 accept (row lock, re-read Keycloak groups, set home group if none, add
  membership, audit) after checking the token: not revoked, not expired, uses < max_uses; uses += 1.
- Group admins can list and revoke their links; realm admins see all.
- Alternatives rejected: LiteLLM /invitation/new (creates LiteLLM users with passwords, bypasses Keycloak, one user,
  fixed 7 days); Keycloak Organizations invite (per-email, organizations != our groups).

## 2. Providers shared with every group
- A realm admin can register a provider account (API key or subscription OAuth) marked "Shared with all groups":
  one LiteLLM deployment, usable by every team (every group), quota/price shown per token.
- Today an account belongs to its owner's group; owners share a % with the group.

## 3. Admin plugin pages
- Accounts and Providers merged into one page: grouped by provider type, each account with its quota or price/token,
  pause/resume per account and per provider.
- Health: a list of checks (LiteLLM /health, readiness, Keycloak, Postgres, Redis, sync, versions, alerts), each
  Healthy or Issue, collapsible with the detailed diagnostics the check can give (error text, last success, latency).
- Requests (moved/refused, realm admin only), Audit log (standard table), Usage (link to web client) unchanged.
