# Stream A progress (group admin role, group-admin API, web "My group", invites)

Branch `work/ga-a-group`, test slot 2, migration `0007a` (group_invites + invite_links; `0008a` unused so far).
Delete at archive.

## Done in code (L1 + mock-API L3 green)
- 3.0 ticked. 3.2/3.3: scope from `roles` (`routes/web/group.py` `scope()`), home change removes the role (existing
  `set_home`), refusals audited (`after.outcome = "refused"`).
- 4.1 `0007a`; 4.2 `/api/web/group/*`; 4.3 `MembershipService.join` + `groupadmin/join.py`; 4.4 rate limits
  `ga_invite` / `ga_write`, source "web (group admin)"; 4.5 OpenAPI + `test_routes.py` + AGENTS rows.
- 5.1-5.5, 6.14 web pages (`server/web/src/views/group.js`, `order-editor.js`, `join.js`, invitation card in `app.js`).
- 8.1 links (`groupadmin/links.py`, `routes/web/invites.py`), logscrub + Caddy/nginx masking + verify probe.
- 8.13 `invite_links.max_days` setting (`links.get_max_days/set_max_days`, `PUT /api/web/invite-links/settings`).
- 8.15 `set_rules` mirrors rules to redis-kc directly (no LiteLLM), compare token (`rules_token`, `expected=`).
- `mail.py` on `KEYCLOAK_SMTP_*` (one mail server), compose passes the settings to keyconnect-api.

## Open
- L2 (slot 2): 4.3 scenarios, 8.1 race over two replicas, 8.15 next request routes with the new order.
- Stack L3: 5.2 flow, 5.3 flow (preview vs routing), 5.5 invite -> accept -> ask-only visibility.
- 5.6 rubric score + axe (axe done in group-admin.spec.ts; rubric score to record).
- 9.10: mock approved with two fixes (done in the mock). Next: real page + `/api/web/group/accounts*` routes through a
  seam onto D's `keyconnect_api.accounts.groupaccounts` (list_for_group, add_api_key, start_login, relogin,
  login_status, login_redirect, update, delete; actor `accounts.scope.Actor.of(principal, source="web (group admin)")`,
  `deps` = the accounts service bundle of the app account routes). The function list below was my proposal; D's
  names above win.
- Use D's `keyconnect_plugin/spare_order.py` and `identity.rules.validate_order` after the merge (web keeps its own
  `order-editor.js` for rendering).
- tests/examples conformance legs for the join-token masking (verify `log-redaction`).

## Interfaces for other streams
- Stream B: `keyconnect_api.groupadmin.links` (`create_link`, `list_links`, `get_link`, `revoke_link`,
  `get_max_days`, `set_max_days`, `lifetimes_allowed`; caller passes session + `Actor`, commits) and
  `keyconnect_api.mail` (`configured`, `send`). `MembershipService.set_rules(..., expected=rules_token(rules))` for
  the plugin's compare token; `MembershipService.join` for accepts.
- Stream D (group accounts 9.9): seam `keyconnect_api.groupadmin.accounts` delegates to D's module
  `keyconnect_api.accounts.group` with these functions (session first, caller commits; raise `KeyConnectError` 403 for
  an account of another group, 404 unknown):
  - `list_group_accounts(session, group_id) -> list[dict]` (id, label, provider_id, provider_name, plan, status,
    limit_pct, windows, managed_by {user_id, name}, needs_sign_in)
  - `connect_key(session, actor, group_id, provider_id, label, api_key, limit_pct) -> dict` (one account)
  - `start_login(session, actor, group_id, provider_id, label, account_id=None) -> dict` (login_id, kind
    "device_code"|"paste_url", verification_uri, user_code, authorize_url; `account_id` = sign in again)
  - `login_status(session, actor, group_id, login_id) -> dict` (status pending|done|failed, account)
  - `finish_login(session, actor, group_id, login_id, url) -> dict` (paste-the-address step)
  - `update_account(session, actor, group_id, account_id, *, label=None, limit_pct=None, paused=None) -> dict`
  - `disconnect(session, actor, group_id, account_id) -> None`
  Routes (mine): `GET/POST /api/web/group/accounts`, `PATCH/DELETE /api/web/group/accounts/{id}`,
  `POST /api/web/group/accounts/{id}/relogin`, `POST /api/web/group/logins`, `GET /api/web/group/logins/{id}`,
  `POST /api/web/group/logins/{id}/redirect`.
