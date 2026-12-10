# Proposal

## Why

pi users connect to KeyConnect today by pasting a static `keyconnect` block into `~/.pi/agent/models.json`
(web-frontend "Copy-only tool snippets"). That block has a hand-kept model list without context window, prices
or reasoning flags. It sends every model over one dialect and cannot follow the API access page's chat
completions family list, and it shows KeyConnect refusals unlabelled.

pi supports provider packages (`pi.registerProvider()` from an extension), with a sign-in that `/login` runs.
So one KeyConnect pi package, published to npm, can list the user's models, pick the right endpoint per model
and sign in with a key from the API access page, using only pi's extension API.

## What Changes

- **New pi package** in `client/pi-provider/` (`"pi": { "extensions": [...] }`, host packages as `"*"` peer
  dependencies, no other dependencies), published to npm as `@blackbelt-technology/pi-keyconnect` by the release
  workflow on every version tag, with the release version.
- **Provider `keyconnect` with its own API `keyconnect`.**
  - It uses pi's provider configuration form (`pi.registerProvider(name, config)`).
  - Its `streamSimple` sends each model through pi-ai's built-in client for the model's recommended API:
    `/v1/chat/completions` for families listed for chat completions, `/v1/responses` for all others. This is
    the same rule protocol-conformance sets.
  - It passes pi's hooks, signal and usage through unchanged.
  - It labels gateway refusals (`x-keyconnect-origin: gateway`) with a ` (KeyConnect)` suffix without rewording
    them, so pi's retry and overflow rules still apply.
- **Models from `GET /v1/models`.** The model refresh maps the caller's list (limits, prices including cache,
  reasoning, input types, recommended API) and persists it where the host persists models, so pi starts offline
  with the last list. `/v1/models` gains the recommended API, the conformance family key and cache prices.
- **Sign-in with an API key from the API access page.** The user already gets a key there.
  - `/login keyconnect` → "KeyConnect" asks for the server address and the key, checks the key against
    `/v1/models`, and stores both as one pi credential.
  - Or `KEYCONNECT_BASE_URL` + `KEYCONNECT_API_KEY` (pi's convention: `apiKey: "$KEYCONNECT_API_KEY"`).
  - No browser sign-in, no server-side sign-in routes, no `!command` values.
- **Website**: the pi snippet says to install the package with `pi install npm:@blackbelt-technology/pi-keyconnect`
  and sign in with `/login keyconnect`, then shows the manual block as the alternative.
- **BREAKING (setup text):** the manual `models.json` block is renamed to `keyconnect-manual`. It never clashes with the
  package's `keyconnect` provider; the snippet and the package README tell users to remove an old `keyconnect`
  entry.

## Capabilities

### New Capabilities
- `pi-provider-package`: the KeyConnect pi package: registration form, the `keyconnect` API and its per-model
  dialect choice, error labelling, model discovery and persistence, `/login keyconnect`, key and server address
  sources, and installation.

### Modified Capabilities
- `gateway-runtime`: the per-user model list carries the recommended API, the conformance family key and cache
  prices.
- `web-frontend`: the pi snippet tells users to `pi install` the package and `/login keyconnect`, and renames the
  manual block.
- `protocol-conformance`: the pi package follows the one-endpoint rule per model and is driven by the suite.
- `release-deployment`: a version tag also publishes the pi package to npm.

## Non-goals

- No browser or device-code sign-in. A later change can add one if copying a key proves too much friction.
- No release step that writes the chat completions family list. It is empty today, so every model's
  recommended API is `responses` until that pre-existing gap is closed.
- No KeyConnect-specific wire protocol. The `keyconnect` API delegates to pi-ai's existing clients.

## Discipline Skills

- `security-hardening`: npm trusted publishing (no token) from the release environment; the key goes only to the
  configured server.
- `doubt-driven-review`: a published package contract other tools depend on.
- `performance-optimization`: `GET /v1/models` keeps its 100 ms p95 budget with the recommended API added.

## Impact

- New: `client/pi-provider/` (TypeScript, no dependencies) and `client/pi-provider-tests/` (tests against pi's
  faux provider and the conformance stack).
- Server: `server/api` `recommended_api`, family key and cache prices in `/v1/models`;
  `KEYCONNECT_CHAT_FAMILIES_FILE` (replacing a hard-coded path).
- Web: `server/web` pi snippet.
- CI: the package's unit tests and conformance leg; an npm publish job in `release.yml`.
- External: the npm scope `@blackbelt-technology` with trusted publishing configured for this repository.
