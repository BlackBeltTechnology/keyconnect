# Design

## Context

See proposal.md (Why). Facts the approach rests on.

**pi provider registration** (pi 1.8.0; `docs/custom-provider.md`, `docs/packages.md`,
`dist/core/extensions/types.d.ts`, `dist/core/provider-composer.js`, `pi-ai/dist/auth/resolve.js`):
- The provider configuration form (`pi.registerProvider(name, config)`) carries `baseUrl`, `apiKey`, `api`,
  `streamSimple`, `models` and `refreshModels(ctx)` (context: resolved `credential`, persisted snapshot `stored`,
  `allowNetwork`, `baseUrl`, signal), plus `oauth { name, login(callbacks), refreshToken, getApiKey }`.
- pi composes this into one provider with `auth.oauth` (from `oauth`) and `auth.apiKey` (from `apiKey`). With both,
  `/login <id>` offers the provider's sign-in and pi's generic "API key" method. Any host that signs in a provider
  calls the same composed `login`.
- A stored credential wins over the environment (`resolveProviderAuth`). For a stored `oauth` credential pi
  hands `getApiKey(credential)` to `streamSimple` as `options.apiKey`; extra credential fields (e.g. `server`)
  are kept through login and refresh, and `refreshModels` receives the credential.
- A registered model without a `baseUrl` makes composition throw. A provider's `streamSimple` serves models whose
  `api` equals the provider's `api`.
- The legacy login callbacks give `onPrompt` (text, `placeholder`, `allowEmpty`), `onProgress` and a signal.
  `onPrompt` has no secret type, so the host decides how a pasted key is shown.
- Host packages belong in `peerDependencies` with `"*"`. `onResponse` receives status and headers only.
- `custom-provider-gitlab-duo` shows a custom API id whose `streamSimple` delegates to built-in clients
  (`openAIResponsesApi`, `openAICompletionsApi` from `@earendil-works/pi-ai/compat`, marked temporary).
- The repository pins only `@earendil-works/pi-ai` 1.5.2 (`tests/conformance/package.json`) and no pi coding agent.

**KeyConnect:**
- Users create API keys on the API access page; the page's snippets use `KEYCONNECT_API_KEY` and the base URL.
- `/v1/models` is built by `routes/models_v1.py` `describe()` from the served cost-map entry (limits possibly
  `None`, input/output and cache costs, capability flags, no model family).
- `chat-completions-families.json` holds display names ("Kimi"). It is checked in as `[]`, and no workflow writes
  it. That gap predates this change and is not fixed here.
- The only `x-keyconnect-origin` header emitted is `gateway`.
- `release.yml` publishes the GitHub release in job `publish` and moves branches in job `branches`;
  `.github/scripts/set-version.py` stamps every version location.

## Goals / Non-Goals

**Goals:**
- One plain pi package, installed from npm, using only pi's extension API.
- No secret on the user's computer beyond the one API key pi stores (or the user's environment holds).
- No new server surface beyond fields in `/v1/models`.

**Non-Goals:**
- No browser or device-code sign-in; no KeyConnect wire protocol of its own.
- Wiring the chat-completions family list into the release workflow (pre-existing gap).

## Decisions

### D1 Provider configuration form, custom API id, a KeyConnect sign-in, no models at registration
The factory registers `{ api: "keyconnect", apiKey: "$KEYCONNECT_API_KEY", streamSimple, refreshModels, oauth: {
name: "KeyConnect", login, refreshToken, getApiKey } }` with no `models` and no `baseUrl`. `apiKey` follows pi's
convention for an environment key; `oauth` is the sign-in that also stores the server address. Every model comes
from `refreshModels`, which sets each model's `baseUrl`. The entry is TypeScript loaded by pi; peer dependencies
are `"*"` and there are no other dependencies.
Rejected:
- a browser (device-code) sign-in: it needs new public server routes and a device page, and users already get
  a key from the API access page;
- `apiKey` only, with the address in an environment variable or a file: an extra setup step outside pi, where a
  sign-in can ask for it;
- plain built-in APIs per model with no custom API: the custom API is the place for labelling and future mapping.

### D2 The `keyconnect` API picks one of two built-in clients
The dialect comes from a package-level map `(server, model id) → recommended API`, so two servers listing
different families never mix. Every network refresh fills it, and the offline path fills it from `ctx.stored`
when the persisted models still carry `recommendedApi`. The model's own field is the second source, and
`responses` the default.
- `chat_completions` → `openAICompletionsApi().streamSimple`;
- otherwise → `openAIResponsesApi().streamSimple`.

Like `custom-provider-gitlab-duo`, it passes a model copy that keeps `api: "keyconnect"`, with `baseUrl` set to
the key's server (D3), and re-emits the inner events into its own stream. `refreshModels` also
sets `api: "keyconnect"` and `provider: "keyconnect"` on every model. Keeping the API id matters: pi-ai's
`transform-messages` drops thinking blocks whose stored `provider`/`api`/`model` differ from the model it replays
against, so a copy with a built-in `api` would lose signatures across turns. Spike 1.2 replays a multi-turn
thinking conversation through the dispatcher to prove the signatures survive.
Every event is unchanged except the terminal `error` labelled below. The caller's hooks, signal and session id go
through. The package's own `onResponse` runs after the caller's and records status and `x-keyconnect-origin` of
each response (retries included); the label uses the last one before the terminal error. On an inner `error`
event with `x-keyconnect-origin: gateway` (transports that report no headers get no label), it appends
` (KeyConnect)` to `errorMessage`. pi's start-anchored patterns still see the original start, and its
unanchored patterns still find their text, so a suffix keeps classification unchanged. Spike 1.2 verifies the
retry decision for a gateway 429; if it changes, errors pass through unlabelled.
A refresh 401 throws an `Error` with the new-key text (`/v1/models` is KeyConnect's own, so a 401 there always
means the key). The models already listed stay.
Rejected: Claude over `/v1/messages` (protocol-conformance already guarantees signatures over
`openai-responses`); parsing error bodies (`onResponse` can't see them).

### D3 One `keyconnect` credential carries key and server
`oauth.login`:
1. asks for the server with `onPrompt` (`placeholder` = `KEYCONNECT_BASE_URL`, `allowEmpty`; an empty answer takes
   the variable);
2. normalises it (`https`, or `http` to a loopback host; strip `/` or `/v1`; refuse other paths);
3. asks for the key with `onPrompt` and calls `GET <server>/v1/models` with it: 401 ends with the refused-key
   text, anything not KeyConnect-shaped with "No KeyConnect server at <address>", and nothing is stored;
4. reports "Signed in to KeyConnect at <server>" with `onProgress`.

It returns `{ access: <key>, refresh: "", expires: Date.now() + 100 years, server }`; `refreshToken` returns the
credential unchanged. `getApiKey` returns `<server>|<key>`, which pi hands to `streamSimple` as `options.apiKey` in
every process using the credential. `streamSimple` splits it, sends the bare key, and uses the server as
`baseUrl` instead of the listed model's, so a signed-in key always goes to its own server. A key without `|`
(the variable, pi's generic API key) goes only to `KEYCONNECT_BASE_URL`.
`refreshModels` resolves the server from `ctx.credential.server`, then `KEYCONNECT_BASE_URL`; a persisted list
never supplies it. pi-ai runs every refresh as an offline phase and then a network phase, and a throw in the
offline phase skips the network phase, so the offline phase never throws: it returns `ctx.stored`'s models, else
the in-process list kept on `globalThis`, else `[]`, each only when its endpoint matches the resolved server. The
network phase fetches `/v1/models` with the bare key (`ctx.credential.access`, else `ctx.credential.key`, else the
variable), calls `ctx.publish({ persist })` itself (the legacy wrapper only publishes `update`), updates the
in-process list and returns the models. On failure it throws, so the offline phase's list stays.
Rejected: short-lived keys behind a refresh token (every refresh would mint a key); `modifyModels` for the address
(it runs only after an OAuth publish).

### D4 `/v1/models` recommended API and cache prices
`catalog/conformance_families.py` maps each conformance family key (`claude`, `kimi`, `glm`, ...) to its display
name, the account `family` value its run uses (`moonshot` for `kimi`, `zai` for `glm`) and through that the
provider definitions in `server/api/src/keyconnect_api/accounts/providers/*.json` whose accounts the run uses
(the provider prefix of a served id, e.g. `anthropic` for `claude`). The family runs deploy one account type each
(`tests/conformance/test_families.py`), so the table is derived from those deployments. A unit test keeps the
display names equal to `.github/scripts/conformance_families.py` `NAMES`.
A family is listed when its display name is in the file. `describe()` adds the family key whenever the prefix
belongs to a known conformance family, and sets `recommended_api = "chat_completions"` when that family is
listed, else `responses`. Account types sharing a prefix (`claude` and `anthropic_api` both serve `anthropic/`)
are treated together. For a `chat_completions` model the package sets pi's per-model `compat` (`thinkingFormat`
and related flags) from a family table in the package, because pi-ai's auto-detection keys on provider and URL
and sees only `keyconnect`.
The path comes from the new setting `KEYCONNECT_CHAT_FAMILIES_FILE` (today a hard-coded constant in
`routes/web/keys.py`). The image bakes the file at `/usr/share/keyconnect/chat-completions-families.json`, the
setting's default, because deployment examples mount a config directory over `/etc/keyconnect` when
`KEYCONNECT_CONFIG_DIR` is set. If the default path is missing but `/etc/keyconnect/chat-completions-families.json`
exists, the reader uses it and logs a warning to set the setting. The file is read once per request, off the
event loop (`anyio.to_thread`); `list_models` passes the set to `describe()`, and `/api/web/access` shares the
reader. A missing file logs a warning once per process. If the existing p95 check fails, the reader caches the
parsed set per process and re-checks the modification time at most once per second. `describe()` also adds
`cache_read_cost_per_mtok` and `cache_write_cost_per_mtok`; the Anthropic shape carries them like the existing
extra fields.

### D5 npm publishing in the release workflow
A new job `npm` in `release.yml` runs after `publish` and before `branches` (which gains `needs: npm`), in the
protected `release` environment with `id-token: write`. It checks out the stamp commit, where `set-version.py`
has stamped `client/pi-provider/package.json`, and runs `npm publish --access public` with npm
trusted publishing (OIDC, no `NPM_TOKEN`), `--tag next` for a `-` version, else `latest`. It does not pass
`--provenance`: npm makes provenance only for public source repositories, and this repository is private. (If
it becomes public, trusted publishing adds provenance by itself.) npm configures a trusted publisher on an
existing package, so the scope owner publishes the first version once by hand (task 5.1); every later version
goes through the job. It first runs
`npm view @blackbelt-technology/pi-keyconnect@<v> version`; if the version exists it skips, so a re-run passes.
`package.json` `files` lists only the extension sources, README and LICENSE; the job checks `npm pack --dry-run`
against that list. On a dry run it runs only `npm publish --dry-run`.
Rejected: `--provenance` (fails from a private repository); publishing before the GitHub release (an npm version can't be withdrawn, so it goes last before the
branches move); a long-lived npm token in repository secrets.

### D6 Website snippet
The pi snippet tells the user to install the package with `pi install npm:@blackbelt-technology/pi-keyconnect` and
sign in with `/login keyconnect` (it names the server address to enter), or to set the two variables instead. The
manual block follows as the alternative under `keyconnect-manual`, with the note to remove an old `keyconnect`
entry.

### D7 Package layout keeps host packages out of the package directory
`client/pi-provider/` has no runtime dependencies and no `node_modules`; pi maps its imports of host packages.
Tests and the conformance leg live in `client/pi-provider-tests/`, a separate npm package that pins pi coding
agent and pi-ai 1.8.x and loads the extension from `../pi-provider` through pi's own extension loader. The
existing conformance harness keeps its pi-ai 1.5.2 pin. `client/pi-provider/package.json` is in
`set-version.py` `LOCATIONS`; the tests package and its lockfile are in `NOT_LOCATIONS`.

### D8 Manual fallback renamed
The `models.json` snippet uses `keyconnect-manual`, so it never clashes with the package's `keyconnect` provider.
The README and the snippet tell users to remove an old `keyconnect` entry.

## Risks / Trade-offs

- **Users copy a key by hand** → the same step every other tool snippet needs. A browser sign-in can be a later
  change.
- **The legacy `onPrompt` has no secret type, so a pasted key may show on screen** → accepted; the README suggests
  `KEYCONNECT_API_KEY` where that matters.
- **pi's generic "API key" method stores no address** → that path needs `KEYCONNECT_BASE_URL`; the no-server error
  says so, and the README recommends the "KeyConnect" method.
- **Another extension reads `keyconnect`'s resolved key** → it gets `<server>|<key>`. Passing it back into
  `streamSimple` works; sending it upstream itself would get a 401. Accepted; the README says so.
- **A spike shows the credential's `server` or the `<server>|<key>` string does not survive pi 1.8.x** → stop and
  ask the user before the package tasks.
- **Spike: pi does not refresh models right after `/login`** → the sign-in scenario says "after the next model
  refresh"; the README names the command that refreshes.
- **Spike: no offline `refreshModels` at start, or `persist` not kept** → the provider starts without models until
  the first network refresh; the "Offline start keeps the last list" scenario is changed.
- **Spike: `recommendedApi` is lost in persistence** → `responses` until the first network refresh. Accepted: only
  a listed family is affected, and none are listed today.
- **A family's recommended API changes during a conversation** → the turn works but loses earlier thinking
  (spike 1.2). Accepted: the list changes only after a conformance run.
- **A listed reasoning family needs a `compat.thinkingFormat` on chat completions** → the package ships a family
  table for every conformance family; the stack leg checks reasoning for each.
- **Users moving from the manual block** → old conversations carry `api: "openai-responses"`, so pi-ai drops their
  earlier thinking when replayed against `keyconnect`. The README and snippet say to start a new conversation.
- **Unknown limits default to 128000 context and 16384 output**, set by the package → a smaller real window may be
  over-filled until the catalog has its limits. Accepted.
- **Models served through aggregator providers** → an aggregator-served model of a listed family gets
  `responses`. The README states the rule.
- **A pi without `@earendil-works/pi-ai/compat`** → the package imports it inside `streamSimple`, still registers,
  and every request ends with "KeyConnect needs a pi that provides pi-ai/compat (tested on 1.8). Use that pi, or
  a KeyConnect pi package release that supports your pi."
- **The npm scope or trusted publishing isn't set up when the first tag is pushed** → the `npm` job fails and the
  branches don't move (the GitHub release is already out). Task 5.1 creates the package and the trusted publisher
  before the first tag and checks them with a pre-release tag; a re-run after fixing it publishes and moves the
  branches.
- **A package version is published but the branches job fails** → re-running skips the publish and moves the
  branches. Accepted.
- **The chat completions family list stays empty in releases** → pre-existing; `recommended_api` is `responses`
  everywhere until fixed.

## Migration Plan

1. Server: `/v1/models` fields and `KEYCONNECT_CHAT_FAMILIES_FILE`, additive.
2. The release publishes the package to npm; the website shows `pi install` and `/login keyconnect`.
3. Users switching from the manual block remove their `keyconnect` entry and start new conversations.
4. Rollback: users can go back to the `keyconnect-manual` block; the `/v1/models` fields are additive. An npm
   version is not unpublished; a fixed version follows.

## Open Questions

None. The npm scope `@blackbelt-technology` (the same scope as the other pi packages) and public publishing are
confirmed.
