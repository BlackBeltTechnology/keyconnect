# docs

Project documentation. Research distillations are in `research/` (own AGENTS.md).

| File | Purpose |
|---|---|
| `architecture.md` | Components and data flow, work packages and file ownership, shared-file rules, frozen contracts (Postgres, redis-kc ledger, events, HTTP surface, settings), LiteLLM internal touchpoints, wave-0 decisions. |
| `deploy.md` | Operator guide (WP-release): requirements, install with `.env` + production overlay, first admin (`kc.sh bootstrap-admin`, kcadm), upgrade (`ops/upgrade.sh`), rollback, backups/alerts/health, restore check and restore, break-glass LiteLLM access. |
| `passkeys.md` | User guide: adding a passkey (offer after a password sign-in, "Add a passkey" in the web client's account area), signing in with one, the password + code fallback. |
| `build-log/` | Per-WP builder hand-off logs (done ids, next tasks, decisions, requests). |
