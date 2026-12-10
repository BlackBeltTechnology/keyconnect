# Tasks

## 1. pi spikes (each gated; fallbacks in design.md Risks)

Group 4 starts only after both spikes have passed, had their fallbacks applied, or been resolved with the
user at a stop-and-ask. Applying a fallback means updating every requirement, scenario, design line and proposal
line it contradicts, not only the scenario named in design.md.

- [x] 1.1 Spike on pi 1.8.x with a throwaway provider registered with `api` id `x`, `apiKey: "$X_KEY"`, an `oauth`
  sign-in that prompts twice and returns a credential with an extra `server` field, and a `refreshModels` that
  returns models carrying an extra field `recommendedApi`. Check:
  - `/login x` offers the provider's sign-in and pi's generic "API key" method; `onPrompt` (placeholder,
    `allowEmpty`) and `onProgress` work;
  - the stored credential keeps `server`, `refreshModels` receives it in `ctx.credential`, and `refreshToken` is
    not called before `expires`;
  - `getApiKey`'s `<server>|<key>` string reaches `streamSimple` as `options.apiKey` unchanged; a stored generic
    API key and `$X_KEY` arrive bare;
  - pi calls `refreshModels` with `allowNetwork: false` at start and lists `ctx.stored`'s models;
    `recommendedApi` survives persistence; `ctx.publish({ persist })` then the wrapper's `publish({ update })`
    keeps the persisted list;
  - with nothing stored and `$X_KEY` unset, pi still starts and only this provider lacks models;
  - whether pi refreshes models right after `/login`, and which command refreshes them by hand.

  Record in `docs/research/spikes/pi-provider-package.md` (the earlier `apiKey`-only results stay as history).
  Verify: each point is marked works or not with the code that shows it; a failure of the `server` or
  `<server>|<key>` points stops before group 4 (design Risks).
- [x] 1.2 Spike the dispatcher (design D2) against the faux stack. From one custom `streamSimple`, call
  `openAIResponsesApi()` and `openAICompletionsApi()` with `baseUrl` `<server>/v1`, chain a caller `onResponse`,
  and record:
  - the paths hit;
  - that both hooks see status and `x-keyconnect-origin: gateway`;
  - the inner `errorMessage` for a `keyconnect_no_room` 429;
  - that pi's retry decision for a gateway 429 is the same with and without the ` (KeyConnect)` suffix;
  - what a turn does when the model's recommended API changed since the previous turn;
  - that a multi-turn thinking + tool conversation replayed through the dispatcher (model copy keeping
    `api: "keyconnect"`) keeps every thinking signature.

  Record in the same doc. Verify: requests reach `/v1/responses` and `/v1/chat/completions`, and the retry
  comparison is stated. If the suffix changes either decision, the labelling requirement is changed to leave
  the message unchanged before group 2. If signatures are lost, stop and ask the user before group 2.

## 2. /v1/models: recommended API and cache prices (gateway-runtime, protocol-conformance)

- [x] 2.1 Add `catalog/conformance_families.py` (family key, display name, serving provider prefixes), derived from
  the account types the family runs deploy in `tests/conformance/test_families.py`. Verify: a test in
  `tests/conformance` checks each family key's providers against those deployments, display names are unique,
  and a test in `tests/release` asserts the display names equal `.github/scripts/conformance_families.py` `NAMES`.
  The provider check is L2 (`KC_STACK_UP=1`): it maps each conformance key to its run's account `family`
  (`kimi` to `moonshot`, `glm` to `zai`, ...), joins that to the `family` field of
  `server/api/src/keyconnect_api/accounts/providers/*.json`, and reads their model prefix.
- [x] 2.2 Write failing L1 tests, then add `recommended_api`, the family key and the cache read and write prices to
  `describe()`
  in both list shapes and `GET /v1/models/{id}`:
  - a model whose provider prefix belongs to a listed family gives `chat_completions`;
  - an empty file or other model gives `responses`;
  - an unreadable file gives `responses` with a warning.

  Call the reader once per request in `list_models`/`get_model` and pass its set to `describe()`. Share one
  reader with `routes/web/keys.py`: read once per request off the event loop, one warning per process while the file
  is missing, falling back to the old `/etc/keyconnect/...` path with a warning if only that exists. The path comes from the new setting `KEYCONNECT_CHAT_FAMILIES_FILE` (default
  `/usr/share/keyconnect/chat-completions-families.json`, where `ops/api/Dockerfile` now bakes the file, outside the
  `/etc/keyconnect` config mount). Correct the `routes/web/keys.py` comment that says the release workflow writes the
  file, and the same claim in the header of `tests/e2e/conformance-families.spec.ts`. Update
  `test_sync_keys_route.py`, which patches the old
  constant, and document the setting in the settings reference, including pointing it outside a config directory
  mounted over `/etc/keyconnect`, with a test that a configured path is read. Verify:
  `uv run pytest server/api/tests/unit/test_gateway_models.py server/api/tests/unit/sync/test_sync_keys_route.py`
  passes and covers the new fields, `tests/e2e/conformance-families.spec.ts` passes after pointing it at the new baked path,
  `KC_PERF=1 KC_STACK_UP=1 uv run pytest tests/integration/test_gateway_models.py -k p95` (the existing 100 ms p95
  check) passes, and `server/api/openapi.json` is regenerated.
- [x] 2.3 Declare `KEYCONNECT_CHAT_FAMILIES_FILE` in
  `docs/deploy/examples/_shared/modules/keyconnect-api/module.toml` and its compose `environment:` with the same
  default, and update the `server/api` and `ops` AGENTS.md rows (families file now behind the setting; correct the
  row that says the release overwrites it). Verify: `uv run pytest ops/deploy` passes and each changed file has a
  row.

## 3. Web client (web-frontend)

- [x] 3.1 API access page, pi snippet (design D6): install the KeyConnect pi package with
  `pi install npm:@blackbelt-technology/pi-keyconnect`, then `/login keyconnect` → "KeyConnect" with the server
  address to enter (shown) and a key from this page; or `KEYCONNECT_BASE_URL` and `KEYCONNECT_API_KEY` instead; then
  the `keyconnect-manual` block and the "remove an older entry" note (it clashes with the package's `keyconnect`
  provider). No other host is named. The Endpoint panel's sentence that pi doesn't read `/v1/models` gains "unless
  you use the KeyConnect pi package". Verify: web unit tests cover each scenario of "Copy-only tool snippets";
  the `server/web` AGENTS.md rows are updated.

## 4. pi package (pi-provider-package)

- [x] 4.1 Scaffold (design D7):
  - `client/pi-provider/package.json`: name `@blackbelt-technology/pi-keyconnect`, `pi.extensions`,
    `keywords: ["pi-package"]`, `"*"` peer dependencies, no other dependencies, `files` (sources, README,
    LICENSE), `publishConfig.access: public`, the repository release version;
  - `client/pi-provider-tests/` pinning pi coding agent and pi-ai 1.8.x and loading `../pi-provider`;
  - the built-in clients imported dynamically from `@earendil-works/pi-ai/compat` inside `streamSimple`; when
    missing, the provider still registers and every request ends with the update message (design Risks);
  - test runner, AGENTS.md;
  - a CI job in `.github/workflows/ci.yml` running its unit tests and `npm pack --dry-run` against `files`;
  - the tests package's lockfile added to the osv scan in `release.yml`; `client/pi-provider/package.json` in
    `set-version.py` `LOCATIONS`, the tests package's `package.json` and lockfile in `NOT_LOCATIONS`.

  Verify: `pi install ./client/pi-provider` with the pinned pi into a clean `PI_CODING_AGENT_DIR` lists
  `keyconnect`, a request resolves `@earendil-works/pi-ai/compat`, `client/pi-provider` has no `node_modules`,
  the CI job runs, and `uv run pytest tests/release` passes.
- [x] 4.2 Registration (design D1): API id `keyconnect`, `apiKey: "$KEYCONNECT_API_KEY"`, `oauth.name`
  "KeyConnect", no models, no `baseUrl`, no `!` values, no network in the factory. Verify: unit tests assert the
  config and that the factory makes no request.
- [x] 4.3 Sign-in and key/address resolution (design D3): `oauth.login` (server prompt with placeholder and empty
  answer, normalisation, key prompt, `/v1/models` check, refused-key and not-KeyConnect texts, `onProgress`
  message, cancel and abort), credential shape, `getApiKey` `<server>|<key>`, `refreshToken` unchanged; address
  from the credential, else `KEYCONNECT_BASE_URL`, and the no-server error; the split in `streamSimple` (a bare
  key goes only to `KEYCONNECT_BASE_URL`). Remove the earlier `apiKey: ""`, `keyconnect.json` and own-variable
  fallback code. Verify: unit tests for each scenario of "Sign in with /login keyconnect", "Key sources", "Server
  address sources" and "The key goes only to its server", against the local fake server.
- [x] 4.4 `refreshModels`:
  - the `/v1/models` mapping (`api` and `provider` = `keyconnect`, name = id, prices with 0 for missing ones,
    `recommendedApi`, the 128000/16384 defaults, per-family `compat` for `chat_completions` models) and the
    dialect map;
  - offline phase never throws (stored list, else the `globalThis` list, else none, each only for the resolved
    server); network phase fetches with the resolved key, persists, updates the `globalThis` list, throws on
    failure;
  - the 401 new-key text; honour the signal.

  Verify: unit tests with a recorded `/v1/models` body for each scenario of "Models come from the caller's model
  list", "Refresh without network or on failure" and "A stored list from another server is dropped", plus one
  test that registers the package in a real pi model registry and sends a request for a refreshed model through
  it.
- [x] 4.5 Dispatcher `streamSimple` (design D2): map lookup, field fallback, `responses` default, `baseUrl` from
  the key's server, key and headers passed, hooks chained (caller first), signal and session id, exactly one
  terminal event. Verify: tests with pi's faux provider for both dialects, abort and payload replacement.
- [x] 4.6 Error labelling: ` (KeyConnect)` suffix only with `x-keyconnect-origin: gateway`. Verify: unit tests per
  scenario of "KeyConnect refusals are labelled, not reworded", plus the retry-equality check from spike 1.2.
- [x] 4.7 Secret hygiene: no key, body or response in logs or files; no local listener. Verify: a test runs a
  failing request with debug logging and greps the output for the key and the body, and a source check finds no
  listen/bind in the package.
- [x] 4.8 Package README: oldest tested pi; `pi install npm:@blackbelt-technology/pi-keyconnect`; `/login keyconnect`
  → "KeyConnect" (server address, key from the API access page), or `KEYCONNECT_BASE_URL` + `KEYCONNECT_API_KEY`;
  pi's generic "API key" method needs `KEYCONNECT_BASE_URL`; the refresh command; after moving from the manual
  block, start a new conversation and remove an old `keyconnect` entry; the narrower chat completions rule for
  aggregator-served models; the `<server>|<key>` resolved key. No other host is named. Verify: the commands are the
  ones the 4.1 install check and the 4.3 tests run, and the oldest tested pi equals the pin in
  `client/pi-provider-tests`.

## 5. npm release (release-deployment)

- [x] 5.1 Create the package on npm (one time, by an `@blackbelt-technology` scope owner, before the first release
  tag): from `client/pi-provider`, version `0.0.0-bootstrap` (not committed), `npm publish --access public --tag
  next`. Verify: `npm view @blackbelt-technology/pi-keyconnect dist-tags` lists the bootstrap version. (Done as
  `0.0.1`, dist-tags `latest` and `seed`; the first release tag moves `latest`.)
- [ ] 5.1a Give the release workflow publish access, as the other `@blackbelt-technology` packages do (npm Trusted
  Publisher over GitHub OIDC, no `NPM_TOKEN`):
  - on npmjs.com, package settings > Trusted Publisher > GitHub Actions: organization `BlackBeltTechnology`,
    repository `keyconnect`, workflow `release.yml`, environment `release`;
  - in GitHub, the `release` environment keeps its tag-only deployment policy (`v*`), so only a tag run can
    publish;
  - package settings > Publishing access: "Require two-factor authentication and disallow tokens", so only the
    trusted publisher can publish.

  Verify: push a pre-release tag (`vX.Y.Z-rc.N`) and the `npm` job publishes it with dist-tag `next` and no token
  (`npm view @blackbelt-technology/pi-keyconnect@X.Y.Z-rc.N`); the steps and the scope owner are recorded in
  `docs/deploy.md` (release section).
- [x] 5.2 `release.yml` job `npm` (design D5): after `publish`, in environment `release` with `id-token: write`,
  on the stamp commit; skip when `npm view` finds the version; `npm publish --access public` (no `--provenance`) with
  `--tag next` for a `-` version, else `latest`; `npm publish --dry-run` on a dry run; `branches` gains
  `needs: npm`. Update the workflow header comment and the `.github` AGENTS.md row. Verify: a release dry run shows
  the `npm publish --dry-run` tarball list, and `uv run pytest tests/release` gains a check that `branches` needs
  `npm` and that `npm` runs only in `release` with `id-token: write`.
- [x] 5.3 The changelog and the deploy upgrade notes name the package and the renamed manual block. Verify: both
  mention `@blackbelt-technology/pi-keyconnect`.

## 6. Integration

- [x] 6.1 Conformance leg in `client/pi-provider-tests` (its own pinned pi; the pi-ai 1.5.2 harness is unchanged):
  drive the package through the test stack in every family, including the Claude thinking + tool multi-turn
  signature check and, with `KEYCONNECT_CHAT_FAMILIES_FILE` pointing at a test file listing one family at a time
  (written into the api container and restored afterwards, as `tests/e2e/conformance-families.spec.ts` does),
  each family over chat completions with reasoning. Wire the stack leg into `ci.yml` and the `release.yml`
  conformance gate, and the live leg into `conformance-live.yml`. Verify:
  `KC_STACK_UP=1 npm run conformance --prefix client/pi-provider-tests` passes locally, and the three workflows
  run the leg.

## 7. Repository hygiene (secret scanning)

- [x] 7.1 Remove user data and literal passwords flagged by secret scanning (GitGuardian "generic password"):
  - full home-directory paths in `docs/research/litellm.md` and `litellm-subscriptions.md` become "a local checkout
    of `BerriAI/litellm`";
  - URLs with `user:password@` in tests become user-only or credential-free URLs where the check only needs
    userinfo present or a driver prefix (`client/src-tauri/tests/rules.rs`, `client/pi-provider-tests` settings
    test, `server/plugin` base-host test, `server/api` `test_db.py`, KPI tests, `ops/deploy` `test_resolve.py`);
  - literal test passwords become generated per run (`secrets.token_hex`): the test Postgres container in
    `server/conftest.py` and `PG_PASSWORD` in `ops/deploy/tests/test_lifecycle.py`;
  - key-shaped placeholders (`sk-abc`, `kc-SECRET-…`) in the spike doc and package tests become neutral values.

  Verify: `git grep` finds no home-directory path, no account name and no `scheme://user:password@` literal outside
  lockfiles; `uv run pytest server ops/deploy tests/release`, `cargo test --test rules` and
  `npm test --prefix client/pi-provider-tests` pass.
- [x] 7.2 `.gitleaks.toml` allowlists `client/pi-provider-tests/test/unit/hygiene.test.ts` (invented keys that must stay
  out of output, like the existing log-scrub tests), since the history scan still sees its earlier key. Verify:
  `gitleaks git --config .gitleaks.toml --exit-code 1 .` finds no leaks.
- [x] 7.3 e2e specs that the pi snippet's extra Copy buttons and repeated family advice made ambiguous scope their
  locators (`api-keys.spec.ts`, `web.spec.ts`, `conformance-families.spec.ts`). Verify: the full e2e suite passes
  on the test stack.

## Workflow follow-up

- Archive the change after review.
