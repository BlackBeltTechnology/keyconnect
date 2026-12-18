# Stream A progress (group admin role, group-admin API, web "My group", invites)

Branch `work/ga-a-group`, test slot 2, migrations `0007a` (group_invites + invite_links), `0008a` (if needed).

## Plan
1. 3.0 prerequisite check; 3.2 scope from `roles`; 3.3 writes via membership service.
2. 4.1 migration; 4.2 `/api/web/group/*`; 4.3 accept/decline; 4.4 audit source + rate limits; 4.5 OpenAPI/AGENTS.
3. 8.1 invite links backend + `/join/<token>`; edge log masking; 8.13 `inviteLinkMaxDays`; 8.15 rules effects.
4. Web: 5.1 sidebar, 5.2 Members, 5.3 Spare order, 5.4 Sharing/Audit, 5.5 invitation card, 5.6 a11y; 9.10 group accounts.

## Status
(see tasks.md for ticks)

## Interfaces assumed from other streams
