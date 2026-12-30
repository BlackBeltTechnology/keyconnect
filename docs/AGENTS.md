# docs

Project documentation, built as a site with MkDocs Material (`/mkdocs.yml`; `uv run mkdocs serve -a 127.0.0.1:8090`). Kept in sync by the `docs-sync` subagent; gates: `ops/docs-impact.py`, `tests/release/test_docs_site.py`. Research distillations are in `research/` (own AGENTS.md).

| File | Purpose |
|---|---|
| `_hooks.py` | MkDocs hook: `on_page_markdown` rewrites `../server|ops|client|tests|openspec|mockups/...` links to GitHub blob URLs in the built site only. See change: group-admins-and-admin-plugin. |
| `admins/` | Admin guide: `index.md` (open the LiteLLM admin site, switcher, common tasks), `plugin.md` (every plugin page with screenshots; Models: sections, search, drawer, connection settings, write-only headers), `litellm.md` (who owns what, AI Gateway behaviour, reconcile, LiteLLM docs links). See change: group-admins-and-admin-plugin. |
| `architecture.md` | Components and data flow, work packages and file ownership, shared-file rules, frozen contracts (Postgres, redis-kc ledger, events, HTTP surface, settings), LiteLLM internal touchpoints, wave-0 decisions. |
| `assets/screens/` | Docs screenshots (PNG, 1440 wide, light) of the built pages with sample data: `plugin-*` by `tests/e2e/docs-screens.plugin-built.spec.ts` (`KC_DOCS_SCREENS=1`), `group-*` = the light baselines of `pages.visual.spec.ts`; `switcher.png` and `ai-gateway.png` from LiteLLM 1.109.1. |
| `build-log/` | Per-WP builder hand-off logs (done ids, next tasks, decisions, requests). |
| `deploy.md` | Operator guide: choose an example (`deploy/examples/`), deploy from a release with `deploy.sh`, first admin (`kc.sh bootstrap-admin`, kcadm), upgrade and migration from 0.x (`deploy.sh migrate/upgrade`), rollback, backups and `restore-check.sh`, staging, settings reference (§11), setups and modules (§12). See change: modular-server-deployment. §2 "Group accounts and provider terms" (subscription logins as group accounts, stream F). Desktop sessions across upgrades/restore (offline idle 90 days, restore signs out apps that refreshed after the backup). See change: never-sign-users-out. |
| `deploy/examples/` | Deployment examples + shared pieces (own AGENTS.md). See change: modular-server-deployment. |
| `get-started/` | `index.md`, `concepts.md` (groups, accounts, keys, routing order, pins, asks), `install.md` (single-host step by step, optional `seed.yaml`, choose a setup, develop locally), `first-admin.md` (`jobs admin-password`, lost password/second check, first group, where admins work). |
| `group-admins/` | `index.md`: group admin guide (Members with Invite person / Team link / Used by / "(not confirmed)", group accounts incl. subscription sign-in, Sharing rules with "Who answers" and limits, Activity, rate limits). See change: group-admins-and-admin-plugin. |
| `index.md` | Docs site home: cards per audience, architecture diagram. |
| `members/` | Member guide: `index.md` (first 10 minutes), `api-keys.md` (keys, tool snippets, models, revoke, devices), `desktop-app.md`, `sharing.md` (routing order, limits, gifts, asks, queue, ask-only). |
| `operate/move-server.md` | "Move to a new server": keep table, full copy (stop, `deploy.sh backup`, copy setup + `.env`, restore per deploy.md section 7), settings only (`jobs settings-export` to `config/seed.yaml` + key files), "Your own Postgres" (same three databases + same `.env`; seed ignored). See change: group-admins-and-admin-plugin. |
| `passkeys.md` | User guide: add a passkey, sign in with one or a password, admin second check, lost password or second check (no reset mail). |
| `testing.md` | Generated test scenarios: pairwise desktop world model (L3) and ask lifecycle state machine (L2), sources (NIST SP 800-142, AETG, ISSTA 2012), factors, constraints, oracles, how to run, first-run findings D1-D5. |
