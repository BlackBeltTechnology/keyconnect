# groupadmin

Group administration (group-administration, D2-D5, D17): group admin scope lives in `routes/web/group.py`; this
package holds invites, invite links, the join path and the read views. Callers pass a session and commit; nothing
calls Keycloak. `links` is mounted by the KeyConnect plugin too (realm admins, any group).

| File | Purpose |
|---|---|
| `__init__.py` | Package docstring. |
| `invites.py` | Ask-only invite of an existing user by exact verified email (`invite_existing`), email invite with a personal join link (`invite_email`, 7 days or the realm maximum; existing home -> 409 `offer=ask_only`), `lookup`, `withdraw`, `decline`, `list_for_group` (status incl. expired, `invite_again_at` 24 h, `made_by.former`), `pending_for_user` (cards), `claim` (atomic accept), `find_personal(hash)`. See change: group-admins-and-admin-plugin. |
| `join.py` | `target(hash)` (link or personal link), `describe` (group, signed in, already member, email match), `accept_token` (personal: verified email must match, else 403 `OTHER_EMAIL`), `accept_invite`; both one `MembershipService.join`. See change: group-admins-and-admin-plugin. |
| `links.py` | `LIFETIMES` 1h/1d/7d/14d/30d, `USES`, `MAX_DAYS` 1/7/14/30 (setting `invite_links.max_days`, default 7): `get_max_days`, `set_max_days(session, actor, days)` (audited, 422), `lifetimes_allowed`, `create_link(session, actor, group, lifetime, max_uses, now, origin)` -> (row, URL once; 422 above max, 20 live max, cleanup of links 30 days past expiry), `list_links`, `revoke_link`, `find(hash)`, `claim` (one UPDATE: not revoked, not expired, under limit), `invalid()` generic 404. See change: group-admins-and-admin-plugin. |
| `tokens.py` | `new_token()` (`token_urlsafe(32)`), `token_hash` (SHA-256 hex), `join_url(origin, token)` (configured base URL only). See change: group-admins-and-admin-plugin. |
| `views.py` | `members` (home first, role, last active), `sharing` (accounts without provider email, gifts, open asks), `order_words` (strategy names), `audit` (group rows in words; link by creator and time; refused marked), `preview_options`, `preview` (`routing.explain` on the redis-kc snapshot, spare only, edited order; ranked list, tried-first skips with reasons, no room). See change: group-admins-and-admin-plugin. Order words and the preview's tried-first rows (skipped, shares nothing) come from `keyconnect_plugin.spare_order` (`sentence`, `preview`, `parts`); no local strategy table (stream F). Rule changes in the Sharing rules page words (`RULES`), changed ones only. |
