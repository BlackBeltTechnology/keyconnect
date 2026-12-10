# client/pi-provider-tests

Tests of `../pi-provider` on a **pinned pi** (`@earendil-works/pi-coding-agent` and `@earendil-works/pi-ai` exactly
`1.8.0`, the oldest tested pi named in the package README; keep both equal). Private npm package, not stamped by
`set-version.py` (its `package.json` and lockfile are in `NOT_LOCATIONS`). Node >= 22.18 runs the `.ts` tests directly
(`node --test`); `test/helpers/register.mjs` resolves pi host packages for the package sources (which have no
`node_modules`), as pi's loader does.

- `npm test`: unit tests: sign-in, key string and address rules, `/v1/models` mapping, refresh phases, dispatcher with the built-in
  clients against a local fake server, error labelling and pi's retry equality, secret hygiene, a real pi
  `ModelRuntime` (registry routing, sign-in, generic key, env key, persistence), and the install check with the pinned pi CLI.
- `KC_STACK_UP=1 npm run conformance` (after `eval "$(ops/test-stack.sh env N)"; ops/test-stack.sh N up --build`):
  the stack leg (task 6.1). Needs `uv` and the repository's Python workspace.

| File | Purpose |
|---|---|
| `package.json` / `package-lock.json` | Pins pi 1.8.0, scripts `test`, `conformance` and `conformance:live`. The lockfile is in the osv scan. |
| `conformance/world.py` | JSON-lines bridge (op `claude_live` reads `KC_LIVE_CLAUDE_OAT` itself) run with `uv run python` from the repo root: builds the test world with `tests/integration/kcfixtures.py` `KcWorld`/`Fake` and `tests/conformance/test_families.py` builders (users, keys, accounts, scripted upstream), writes and restores the chat completions families file in the api container, reads the fake's requests. |
| `test/helpers/env.ts` | `withEnv` (package variables, temp dir, fresh package state), `STATE_KEY`. |
| `test/helpers/fake-server.ts` | Local fake of `GET /v1/models` (`validKey` -> 401 for other keys), `POST /v1/responses`, `POST /v1/chat/completions` (SSE, scripted turns/failures/hangs, request log); wire shapes ported from `tests/conformance/faux.py`. |
| `test/helpers/provider.ts` | Registers the factory against a recording pi, refresh context, `listed`, `drain`, `userContext`. |
| `test/helpers/register.mjs` | `registerHooks` resolver for `@earendil-works/*` imports from `../pi-provider/src`. |
| `test/helpers/serve-fake.ts` | Runs the fake until killed (manual checks with a real pi). |
| `test/helpers/world.ts` | Node client of `conformance/world.py`. |
| `test/fixtures/models.json` | Recorded-shape `/v1/models` body (four models: responses, chat completions + family, no prices/limits). |
| `test/unit/login.test.ts` | `oauth.login` against the fake: prompts, empty server answer, normalisation, 401 / unreachable / not-KeyConnect texts, cancel and abort, credential shape, `getApiKey`, `refreshToken`. |
| `test/unit/settings.test.ts` | `splitKey`, address rules (https/loopback, `/v1`), no-server text, fixed texts; `keyconnect.json` is not read. |
| `test/unit/models.test.ts` | Mapping, server/key from the credential, offline/network phases, stored list from another server dropped, reload survival, 401 text, dialect map. |
| `test/unit/stream.test.ts` | Dispatcher: both dialects, `<server>|<key>` split and bare key, no-key / no-server errors, payload/response/stream hooks, session id, abort, one terminal event, no-compat message. |
| `test/unit/labelling.test.ts` | ` (KeyConnect)` suffix only with gateway origin; retry/overflow decision equal with and without it. |
| `test/unit/registration.test.ts` | Config shape (`oauth`, `$KEYCONNECT_API_KEY`), factory without network, pi's extension loader, real `ModelRuntime` (both login methods, sign-in credential, routing with the bare key to its server, generic key + variable, env key, 401, persistence). |
| `test/unit/hygiene.test.ts` | No key/body in output with debug logging, no listener/file write/command in the sources. |
| `test/unit/package.test.ts` | `package.json` shape, no deps/node_modules, `npm pack --dry-run` file list, README names the pin. |
| `test/unit/install.test.ts` | Pinned pi CLI: `pi install ../pi-provider`, `--list-models`, `pi -p` over both dialects. |
| `test/conformance/families.test.ts` | Stack leg (signs in through "KeyConnect" against the stack): every family over responses; Claude three-signature replay byte-identical; each family listed for chat completions (families file) with reasoning. |
| `test/conformance-live/claude.test.ts` | Live leg (`KC_CONFORMANCE_LIVE=1`, secret `KC_LIVE_CLAUDE_OAT`, run locally only; no workflow runs it): real Claude thinking + tools over three turns; every received `encrypted_content` replayed identical and in order. Skips without `KC_CONFORMANCE_LIVE`. See change: add-pi-provider-package. See change: simplify-ci-workflows |
