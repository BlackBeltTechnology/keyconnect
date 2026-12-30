# keyconnect

## Project Overview

KeyConnect is a lean key router built on **unmodified LiteLLM** (updated by hand at each release). It adds
subscription OAuth accounts, quota sharing inside Keycloak groups, security, per-user usage KPIs,
a web client and a Tauri 2 desktop app. Server: a thin LiteLLM plugin (`server/plugin`, extension
points only, never a fork) plus `keyconnect-api` (`server/api`, Python, uv); web client
`server/web` (Vite); desktop app `client/` (Rust, Tauri 2); stack `ops/`. Main goal: no silent
message drops and no lost thinking signatures. Design and requirements:
`openspec/specs/` (current), history in `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/` (see `PROJECT.md`), research in `docs/research/`.

> Keep this root file lean. It loads into every agent turn — verbose doctrine
> buries the rules the model must follow (signal dilution). Route per-file and
> task-specific detail into the directory `AGENTS.md` tree and `docs/`; keep
> only always-on doctrine here.

## Code Instructions

Behavioral guidelines to reduce common coding mistakes. Bias toward caution over
speed. For trivial tasks, use judgment.

### 1. Think Before Coding

- State assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- Never speculate about code you have not opened. Consult the doc tree
  (`kb agents <path>` / `kb_search`) first, then read the specific file.
- Before any major change, confirm the plan.

### 2. Simplicity First

- Minimum code that solves the problem. Nothing speculative.
- No features beyond what was asked; no abstractions for single-use code.
- No error handling for impossible scenarios.
- DRY: extract a shared helper when a pattern repeats; don't pre-extract for one call site.

### 3. Surgical Changes

- Touch only what you must. Match existing style.
- Don't refactor things that aren't broken.
- Remove imports/variables your changes made unused; leave pre-existing dead code (mention it).
- Every changed line traces directly to the request.

### 4. Goal-Driven Execution (TDD)

- Turn tasks into verifiable goals with explicit success criteria.
- Write or update tests first, verify they fail, then write the minimal implementation to pass.
- For multi-step tasks, state a brief plan with a verify step each.

### 5. Communication

- Give a high-level explanation of what changed — don't dump diffs without summary.

## Commands

<!-- Filled from the detected project stack; edit if your commands differ. -->

```bash
uv sync --all-packages --all-groups                      # Python workspace (plugin + api)
npm ci --prefix server/web && npm ci --prefix client     # web client, Tauri CLI
uv run pytest server ops/deploy                          # L1 Python (incl. the deploy engine and examples)
npm test --prefix server/web                             # L1 web
cargo test --manifest-path client/src-tauri/Cargo.toml   # L1 desktop
eval "$(ops/test-stack.sh env 1)"; ops/test-stack.sh 1 up --build  # test stack, slot 1 (test example, deploy.sh)
ops/test-stack.sh 1 web                                  # web change into the running slot, 1 s (`1 api`: 16 s); keep the slot up while you work
KC_STACK_UP=1 uv run pytest tests/integration tests/conformance  # L2 + conformance on it
uv run pytest tests/examples -m examples -k single_host  # one deployment example leg (CI runs them all)
ops/staging.sh up                                        # local staging, https://kc.localhost:8443
ops/test-containers.sh [--clean]                          # leftover test containers
ops/docker-clean.sh [--dry-run|--schedule]               # free Docker disk (unused slot images, cache, anon volumes)
npx --prefix tests/e2e playwright test -c tests/e2e      # L3
npx --prefix tests/e2e playwright test -c tests/e2e/stack-state.config.ts  # L3 that changes stack-wide state, after it
npx --prefix tests/e2e playwright test -c tests/e2e/admin-mock.config.ts  # L3 on the admin mock (no stack)
```

Always clean up test Docker resources when you finish, also after an aborted or failed run: `ops/test-stack.sh N
down` for every slot you started, then remove leftover `keyconnect-sN-*` containers and `keyconnect-sN_*` volumes and
networks, run `ops/test-containers.sh --clean`, and stop one-off containers you ran (e.g. gitleaks). Never touch
`keyconnect-staging` or containers you didn't start.

## UI

Before any UI work (page, component, CSS, icon, visible text, mock) load the skill `keyconnect-design`; rules in
`ui-contract.md`. The skill describes the look in words; no page is the reference.

## Docs

User docs (`docs/`, `README.md`, MkDocs site) change in the same step as the behavior they describe. After any
change to behavior, UI, config or setup, spawn the `docs-sync` subagent (`.pi/agents/docs-sync.md`, `@fast`) before
commit. Gates: `ops/docs-impact.py` exits 0 and `uv run pytest tests/release/test_docs_site.py` passes.

## OpenSpec

This project uses OpenSpec for spec-driven changes. Place change artifacts at
`openspec/changes/<name>/`. Prefer `openspec change new <name>` to scaffold.

Update the change's specs, design and tasks in the same step as every decision or code change (scope cut,
mock approval, behaviour change), then run `openspec validate <change> --strict`. Never leave them for later.

When authoring a proposal, add a `## Discipline Skills` line to `proposal.md`
naming the `eng-disciplines` skills its tasks will trigger (mapped via the
checkpoint table below); omit only when none apply. This needs no edit to any
openspec skill — the implement loop reads the proposal artifact unchanged, so
the named skills enter its context and get invoked.

## Discipline Skills

During implementation, invoke the matching `eng-disciplines` skill when a task
signal appears. Skills auto-trigger on natural language, but the implement loop
may never utter the phrase — this table makes the mapping explicit (signals are
observable in the diff / `tasks.md`, not vague intent):

| Task signal (in diff / tasks.md) | Skill |
|---|---|
| touches auth, untrusted input, secrets, webhooks, PII | `security-hardening` |
| spec has a latency/throughput budget, or a large-data / high-traffic path | `performance-optimization` |
| new endpoint, job, external call, or "can't tell what happened in prod" | `observability-instrumentation` |
| non-trivial/irreversible step (migration, public API, cross-boundary) BEFORE it stands | `doubt-driven-review` |
| a bug surfaces mid-implementation | `systematic-debugging` |
| runtime state opaque, `console.log` insufficient | `node-inspect-debugger` |
| feature works + tests pass but the implementation feels heavy | `code-simplification` |

The end gates (`code-review`, `code-quality`) remain unchanged and run at completion before commit.

<!-- dox-doctrine -->

## DOX doctrine

Per-turn DOX doctrine — the kb-first READ discipline and the directory `AGENTS.md`
WRITE discipline — is injected by the `pi-dashboard-kb-extension`. Tune it in
`.pi/dashboard/knowledge_base.json` under the `doctrine` key (`inject`, `write`).
