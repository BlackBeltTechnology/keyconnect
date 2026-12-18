# server/api/tests/unit/groupadmin

Group-admin L1 tests: Postgres in Docker (skips without), fakeredis, membership service on a `Sync` whose LiteLLM
answers 503, principal resolved from the records for the cookie's user, real CSRF check.

| File | Purpose |
|---|---|
| `conftest.py` | `db`, `redis`, `svc`, `rt`, `seeded` (platform/design/data; ana and kenji group admins, priya, ben, bob, boss realm admin, lone without group), `client`, `ga.as_user(uid, csrf=True)`. |
| `test_group_routes.py` | Scope (member, no home, other group, ask-only group, role removed, home change ends role and keeps the invite), members, add person (link once, mail, offer ask-only), invites accept/decline/expire/24 h/withdraw, remove ask-only vs home member, home change 403, settings + compare token, keys not allowed, audit in words, 429 at 21 invites / 61 writes. See change: group-admins-and-admin-plugin. Audit words = shared sentence ("Ben first, then expiring tokens first"), preview validated by `rules.validate_order`. |
| `test_invite_links.py` | Link once + hash only, forged host, 422 above max / role field, IDOR 403 (create/list/revoke), realm admin any group, 20 live, maximum setting (8.13), generic 404 for every invalid state, join ask-only/home, member uses no slot, revoke, last slot race, CSRF, personal link email match, held sign-in, 31st lookup 429, token scrubbed from logs, cleanup. See change: group-admins-and-admin-plugin. |
| `test_preview.py` | Preview re-ranks with the edited order (reset vs headroom), tried-first skipped with reason, shares nothing, no room, keys not allowed / non-member, options. See change: group-admins-and-admin-plugin. |
