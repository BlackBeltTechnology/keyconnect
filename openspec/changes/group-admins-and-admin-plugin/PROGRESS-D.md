# Stream D progress (sharing rules additions, desktop app v4, group accounts backend)

Branch `work/ga-d-desktop`, test slot 6, migration `0013d` (`0014d` unused).

## Status
- Done: 9.1, 9.3, 9.4, 9.5, 9.9 (backend; routes and UI by stream A, 9.10). 2.x were already done.
- Open: 9.2 (mock + admin-mock test done; the built plugin page is stream B's 6.3), 6.14 (built by stream A with 5.3;
  stream D delivered `keyconnect_plugin/spare_order.py` + `identity/rules.validate_order`).

## Interfaces for other streams
- Rules: `spareMovable` (bool, default true) in the group's sharing rules; the membership service's rules write runs
  `sharing.apply_bounds`, which moves the spare tokens last in every queue when it is off.
- `GET /api/app/queue` -> `spare_movable`; `GET /api/app/group/accounts` rows -> `last_asked_at`;
  `PUT /api/app/accounts/{id}/sharing` is partial.
- Group accounts service `keyconnect_api.accounts.groupaccounts` (actor = `accounts.scope.Actor.of(principal,
  source="web (group admin)")`):
  - `list_for_group(session, actor, group_id) -> list[dict]` (`views.own` rows, needs-sign-in first)
  - `add_api_key(deps, actor, group_id, provider_id, values, weekly_budget_usd=None, label=None) -> dict`
  - `start_login(deps, actor, group_id, provider_id, *, use_device_code=False, label=None) -> logins.Started`
  - `relogin(deps, actor, account_id, *, use_device_code=False) -> logins.Started`
  - `login_status(deps, actor, login_id) -> logins.Status`
  - `login_redirect(deps, actor, login_id, redirect_url) -> logins.Status`
  - `update(deps, actor, account_id, *, label=None, limit_pct=None, paused=None) -> dict`
  - `delete(deps, actor, account_id) -> None`
  Errors are `KeyConnectError` (403 scope, 404 personal/unknown, 400 limit, 409 name / realm-admin pause).
- Spare order: `keyconnect_plugin.spare_order.parts/join/sentence/preview`.
