# docs

Project documentation. Research distillations are in `research/` (own AGENTS.md).

| File | Purpose |
|---|---|
| `architecture.md` | Components and data flow, work packages and file ownership, shared-file rules, frozen contracts (Postgres, redis-kc ledger, events, HTTP surface, settings), LiteLLM internal touchpoints, wave-0 decisions. |
| `deploy.md` | Operator guide: choose an example (`deploy/examples/`), deploy from a release with `deploy.sh`, first admin (`kc.sh bootstrap-admin`, kcadm), upgrade and migration from 0.x (`deploy.sh migrate/upgrade`), rollback, backups and `restore-check.sh`, staging, settings reference (§11), setups and modules (§12). See change: modular-server-deployment. |
| `deploy/examples/` | Deployment examples + shared pieces (own AGENTS.md). See change: modular-server-deployment. |
| `passkeys.md` | User guide: adding a passkey (offer after a password sign-in, "Add a passkey" in the web client's account area), signing in with one, the password + code fallback. |
| `testing.md` | Generated test scenarios: pairwise desktop world model (L3) and ask lifecycle state machine (L2), sources (NIST SP 800-142, AETG, ISSTA 2012), factors, constraints, oracles, how to run, first-run findings D1-D5. |
| `build-log/` | Per-WP builder hand-off logs (done ids, next tasks, decisions, requests). |
