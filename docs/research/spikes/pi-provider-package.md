# Spikes 1.1 and 1.2: pi provider registration and the dispatcher

Change `add-pi-provider-package`, tasks 1.1 and 1.2. Run on pi coding agent **1.8.0** and pi-ai **1.8.0** (the
pins in `client/pi-provider-tests/package.json`; the global `pi` on PATH is also 1.8.0). Everything ran in temp
directories (`PI_CODING_AGENT_DIR`, `HOME` redirected); nothing was installed into the user's pi.

Result: **both spikes pass. No stop-and-ask condition and no fallback is triggered.** Two small findings change the
implementation (marked "Note").

## Method

- **1.1** a throwaway extension (below) registered with the same shape as D1 (`api: "x"`, `apiKey: ""`, no `oauth`,
  `streamSimple`, `refreshModels` returning models with an extra `recommendedApi`). Driven three ways:
  1. pi's own `ModelRuntime` (what pi uses), created like pi does (`modelsPath` under a temp dir, so the
     file-backed `models-store.json` persists), calling `refresh`, `login`, `checkAuth`, `streamSimple`;
  2. the real `pi` CLI: `pi install <dir>` into a clean `PI_CODING_AGENT_DIR`, then `pi --list-models`;
  3. the real interactive pi in tmux: `/login`, `/model`.
- **1.2** a throwaway dispatcher (same code shape as D2: dynamic `import("@earendil-works/pi-ai/compat")`, model copy
  that keeps `api: "keyconnect"`, inner events re-emitted, ` (KeyConnect)` on a terminal error whose last response had
  `x-keyconnect-origin: gateway`) against a **minimal local HTTP fake** (not the Python faux stack): GET `/v1/models`,
  POST `/v1/responses` and `/v1/chat/completions` as SSE, scripted turns and scripted errors, every request recorded.
  Wire shapes are ported from `tests/conformance/faux.py`. The fake is kept as the test helper
  `client/pi-provider-tests/test/helpers/fake-server.ts`; the conformance leg (6.1) uses the real stack instead.

Throwaway provider for 1.1 (the full file was `ext11.ts`; the extension logged to a file):

```ts
pi.registerProvider("x", {
  api: "x", apiKey: "",
  streamSimple(model, _ctx, options) { log({ apiKeyIsEmpty: options?.apiKey === "", api: model.api, recommendedApi: model.recommendedApi }); throw new Error("stop"); },
  async refreshModels(ctx) {
    log({ allowNetwork: ctx.allowNetwork, credType: ctx.credential?.type, credKeyLen: ctx.credential?.key?.length, storedIds: ctx.stored?.models?.map(m => m.id) });
    if (!ctx.allowNetwork) return ctx.stored?.models ?? [];
    const models = [mk("m1", "chat_completions"), mk("m2", "responses")];   // mk adds recommendedApi
    await ctx.publish({ persist: { models: models.map(m => ({ ...m, provider: "x" })), checkedAt: 1 } });
    return models;
  },
});
```

## 1.1 results, first round (pi 1.8.0, `apiKey`-only design; history, superseded by the second round below)

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | `/login x` offers pi's generic "API key" method and stores `{ type: "api_key", key }` | **works** | Real TUI: `/login` → "Sign in with an API key" → provider list shows `x ✓ fallback` → prompt "Enter API key" → "Saved API key for x. Credentials saved to …/auth.json". `auth.json`: `{"x":{"type":"api_key","key":"<key>"}}`. Via `ModelRuntime.login("x","api_key",…)`: prompt `{"type":"secret","message":"Enter API key"}`, method name `API key`. Composer: `composeApiKeyAuth` runs because `rawKey !== undefined` (`""`). |
| 2 | stored key reaches `refreshModels` (`ctx.credential.key`) and `streamSimple` (`options.apiKey`); nothing stored gives `""` | **works** | Log with key stored: refresh `credType: api_key, credKeyLen: 11`; stream `apiKeyIsEmpty:false, apiKeyLen:11`. Nothing stored: network phase `credType: "api_key", credKeyLen: 0` (pi resolves `""`, does not throw) and stream `apiKeyIsEmpty:true`. `checkAuth` gives `{type:"api_key",source:"configured API key"}` with nothing stored, `"stored credential"` after login. Note: the credential of the network phase is an `api_key` credential with `key: ""`, not `undefined`, so the package tests `ctx.credential?.key` for non-empty. |
| 3 | pi calls `refreshModels` with `allowNetwork: false` at start and lists `ctx.stored`'s models | **works** | After a restart (new runtime, same files) the log shows `allowNetwork:false … storedIds:["m1","m2"]` and the models were listed after the offline phase alone. Real pi start also refreshes **with network in the background** (log shows `allowNetwork:true` a few seconds after start) and `/model` refreshes again ("Model catalogs refreshed."). |
| 4 | `recommendedApi` survives persistence and reaches `streamSimple`'s `model` | **works** | `models-store.json` holds `"recommendedApi": "chat_completions"` per model; after restart `getModel("x","m1").recommendedApi === "chat_completions"` and the stream log shows `recommendedApi:"chat_completions"`. (Extra fields survive `applyExtension`'s `...definition` spread and the store's structured clone.) |
| 5 | `ctx.publish({ persist })` followed by the wrapper's `publish({ update })` keeps the persisted list | **works** | `published-persist` in the log, then the composer's own `publish({update})`; `models-store.json` still holds both models and a restart lists them (point 3). |
| 6 | with nothing stored pi still starts and only this provider lacks models | **works** | `pi --list-models x` with the package installed and no `auth.json`: starts, exit 0, no error; only the generic "No models available" warning. Interactive pi starts normally. `ModelRuntime.refresh({allowNetwork:true})` with nothing stored: `errors: []`, network phase ran with key `""`. |
| 7 | how pi composes an old `models.json` `keyconnect` entry with the package | **works, extension wins** | `models.json` `providers.x = {baseUrl, apiKey:"OLDKEY-literal", api:"openai-responses", models:[{id:"old"}]}` plus the package: composes without error; before the first refresh `getModels("x")` still lists the old model (`old`, api `openai-responses`); after the offline/network refresh the list is the package's models only (extension `models` replace config models); the old literal key is **not** used (`apiKey ""` of the extension wins in `configuredApiKey`; resolved key length 0). So an old entry is harmless to a request but shows its stale model until the first refresh; README keeps saying to remove it. |
| 8 | which pi command refreshes models by hand after a key is stored | **`/model`** (opens the selector, which refreshes catalogs with network: "Model catalogs refreshed."); `pi update` ("Update pi, extensions, or model catalogs"). pi also refreshes in the background at every start. | TUI capture after `/model`: log shows `allowNetwork:true` and `published-persist`, models `m1 [x]`, `m2 [x]` listed. |

Notes from 1.1:

- **Note (`pi auth login`)**: `pi auth login keyconnect --api-key` does **not** work for an extension provider in
  1.8.0 ("Unknown provider"; it lists built-in providers only). The README must not offer it. The in-session `/login`
  → "Sign in with an API key" → `keyconnect` works.
- **Note (empty variable)**: the throwaway package used `process.env.PI_CODING_AGENT_DIR ?? default`; an empty
  `PI_CODING_AGENT_DIR=` then skips the default. The package must treat an empty value as unset (`||`).
- pi's key prompt is a plain text input: the pasted key is visible on screen while typing (`> k-spike-123` in the
  capture). That is pi's behaviour for every provider.
- After `/login` pi reports "no default model is configured for provider x. Use /model to select a model" when the
  list is still empty (offline). With network pi refreshes by itself; `/model` shows the models.
- `/login` shows the provider as `x ✓ fallback` before any key (the empty registered key counts as configured).
  This is the accepted "pi treats the provider as configured even with no key" risk.

## 1.2 results (pi-ai 1.8.0 clients, local fake)

Throwaway dispatcher as above, registered through pi's `ModelRuntime`, models carrying `api: "keyconnect"`,
`provider: "keyconnect"`. Output of the run:

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | model routes through the registry to the custom `streamSimple` | **works** | `runtime.getModel("keyconnect","claude-x")` has `api: keyconnect`; `runtime.streamSimple` reaches the dispatcher. |
| 2 | paths hit | **works** | `claude-x` (responses) → `POST /v1/responses`; `kimi-x` (chat_completions) → `POST /v1/chat/completions`; both with `Authorization: Bearer <key>` from `options.apiKey`. |
| 3 | both hooks see status and `x-keyconnect-origin` | **works** | caller `onResponse` (chained first) saw `{"status":200,"origin":"gateway"}` for each dialect, and so did the package's own hook. |
| 4 | inner `errorMessage` for a `keyconnect_no_room` 429 | recorded | responses client: `keyconnect API error (429): {"message":"No room: every account in your group is at its limit","type":"keyconnect_no_room","code":"keyconnect_no_room"}`; completions client: `429: {"message":"No room: …","type":"keyconnect_no_room",…}`. With the suffix: same text + ` (KeyConnect)`. A 401 with no origin header stays unlabelled (`keyconnect API error (401): {"message":"Incorrect API key"}`). The first line of the responses message begins with the provider id (`keyconnect API error`), which is the built-in client's own text. |
| 5 | pi's retry decision for a gateway 429, with and without the suffix | **identical** | pi decides with `isContextOverflow(message, contextWindow)` (false → compaction not used) then `isRetryableAssistantError(message)` (`agent-session.js` `_isRetryableError`; both are exported by pi-ai/compat). Compared plain vs ` (KeyConnect)` for the two real 429 messages and for 429 plain, 500, 503, 401, "exceeded your current quota", "Connection error.", and a 400 `context_length_exceeded`: retryable/overflow were equal in every case (`true/false` for 429/500/503/quota/connection, `false/true` for the overflow, `false/false` for 401). The labelling requirement stands. |
| 6 | multi-turn thinking + tool conversation keeps every signature | **works** | Turn 1 (fake sends a reasoning item with `encrypted_content: "SIG-ABC-1"` plus a function call): pi's message has a thinking block with `thinkingSignature` (the reasoning item JSON), `api/provider: keyconnect`. Turn 2 replayed through the dispatcher: the request's `input` contains **1** reasoning item and its `encrypted_content === "SIG-ABC-1"` (byte-identical). **Negative control**: the same history replayed against a model copy whose `api` is `openai-responses` sends **0** reasoning items (pi-ai's `transform-messages` drops thinking whose stored `api` differs), which is why the copy keeps `api: "keyconnect"`. |
| 7 | what a turn does when the recommended API changed since the previous turn | recorded | Turn 1 over responses with thinking + tool call, then the map switches to `chat_completions`: turn 2 goes to `POST /v1/chat/completions` and succeeds (`stopReason: stop`). The earlier thinking block is **not** sent (chat completions has no field for it) and the assistant tool call is replayed with its original combined id (`call_1\|fc_2` shape: pi's responses ids are `<call_id>\|<item id>`). So the turn only loses earlier thinking: **accepted** per design. |

Note (7): the combined tool-call id with `|` is replayed unchanged when the dialect switches inside one conversation.
A real upstream with a strict id pattern (Claude through LiteLLM's chat completions) may refuse it. That needs a change
of recommended API in the middle of a conversation, which only happens when the operator edits the family list; it is
listed in the README limits, not fixed here.

## Gates

- 1.1 stop condition "pi's start breaks": **not hit** (point 6).
- 1.1 fallbacks (no offline refresh / `persist` not kept / `recommendedApi` lost): **none hit** (points 3-5).
- 1.2 labelling changes a retry decision: **no** (point 5). Signatures lost: **no** (point 6). Switch fails: **no**
  (point 7).

## Reproduce

`client/pi-provider-tests` has the pins; the throwaway scripts were `spikes/ext11.ts`, `run11a.ts`, `run11b.ts` and
`run12.ts` (deleted after this record; the behaviour they proved is pinned by the package tests: registry routing,
dispatcher, labelling, persistence). The pi CLI checks: `PI_CODING_AGENT_DIR=$(mktemp -d) pi install <dir>` with a
`package.json` carrying `pi.extensions`, then `pi --list-models`; interactive `/login`, `/model` in tmux.

## 1.1 results, second round (pi 1.8.0, `$KEYCONNECT_API_KEY` + `oauth` design)

Re-run for the revised D1/D3 (change `add-pi-provider-package`, task 1.1). Throwaway provider `x`:
`api: "x"`, `apiKey: "$X_KEY"`, `streamSimple` that logs `options.apiKey` and `model.recommendedApi`, `refreshModels` that
logs its context and returns `m1`/`m2` with `recommendedApi` (network phase calls `ctx.publish({ persist })`), and
`oauth { name, login, refreshToken, getApiKey }` where `login` calls `onPrompt({message:"Server", placeholder, allowEmpty:true})`,
`onPrompt({message:"Key"})`, `onProgress`, and returns `{ access: key, refresh: "", expires: now + 100 years, server }`;
`getApiKey` returns `${c.server}|${c.access}`; `refreshToken` logs and returns its credential. Driven through pi's
`ModelRuntime` (temp dir, file-backed `auth.json` and `models-store.json`, package loaded with `discoverAndLoadExtensions`)
and the real `pi 1.8.0` (`pi install <dir>`, then the interactive TUI in tmux and `pi --list-models`). Pins: pi coding
agent and pi-ai 1.8.0. Throwaway files deleted after the run.

Result: **every point works. No stop condition is hit** (`server` is kept; `<server>|<key>` reaches `streamSimple` unchanged).

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | `/login x` offers the provider's sign-in and pi's generic "API key" method | **works** | Composed provider: `auth.oauth.name = "X sign-in"` and `auth.apiKey.name = "API key"`. TUI `/login` lists "Sign in with an account" and "Sign in with an API key"; the provider shows under the account list as `X sign-in`. |
| 2 | `onPrompt` (placeholder, `allowEmpty`) and `onProgress` | **works** | Prompts reach the host as `{"type":"text","message":"Server","placeholder":"X_SERVER","allowEmpty":true}` and `{"type":"text","message":"Key"}`; progress as `{"type":"progress","message":"Signed in at …"}`. TUI shows the placeholder as `e.g., X_SERVER`; an empty Enter on the allowEmpty prompt returns `""` to `login` (log `server:""`). `callbacks.signal` is passed (`signal:true`). The progress line is transient in the TUI (not visible in the final capture). |
| 3 | stored credential keeps `server`; `refreshModels` receives it in `ctx.credential`; `refreshToken` not called before `expires` | **works** | `auth.json`: `{"x":{"access":"sk-abc","refresh":"","expires":4950495036464,"server":"https://kc.example.com","type":"oauth"}}`. Every refresh log: `cred:{type:"oauth",server:"https://kc.example.com",access:"sk-abc"}`. No `refreshToken` log line in any run (expiry 100 years out). |
| 4 | `getApiKey`'s `<server>|<key>` reaches `streamSimple` unchanged; stored generic key and `$X_KEY` arrive bare | **works** | Stream log: `apiKey:"https://kc.example.com|sk-abc"` for the sign-in credential; `apiKey:"bare-key"` after pi's generic API key login (`{type:"api_key",key:"bare-key"}`); `apiKey:"env-key"` with `X_KEY=env-key` and nothing stored. |
| 5 | the variable as pi resolves it reaches `refreshModels` | **works** | With `X_KEY=env-key` and nothing stored the network phase gets `cred:{type:"api_key",key:"env-key"}` (so `ctx.credential.key` carries the variable; the sign-in credential carries `access`). |
| 6 | pi calls `refreshModels` with `allowNetwork: false` at start and lists `ctx.stored`'s models; `recommendedApi` survives persistence; `publish({ persist })` then the wrapper's `publish({ update })` keeps the list | **works** | After a restart (new runtime, same files) the log shows `allowNetwork:false … storedIds:["m1","m2"]`; `getModel("x","m1").recommendedApi === "chat_completions"` (also in `models-store.json`); the stream log shows the same field. Real `pi --list-models` in a fresh process lists `x m1`, `x m2` from the store alone. |
| 7 | nothing stored and `$X_KEY` unset: pi still starts, only this provider lacks models | **works** | Offline phase: no error, 0 models; network refresh gives pi's own error `Failed to resolve API key for provider "x" from environment variable: X_KEY` (our `refreshModels` is not called). Real pi started normally ("No models available" warning). Consequence: the package's no-server and no-key texts appear only when a key exists; with no key pi's own message shows. |
| 8 | does pi refresh models right after `/login`; which command refreshes by hand | **real pi: yes; runtime: only offline** | Real pi TUI: after the login the log shows an offline refresh, then `allowNetwork:true` with the new credential and `published` (a network refresh right after sign-in); `/model` also refreshes ("Model catalogs refreshed.") and lists `m1 [x]`, `m2 [x]`. A bare `ModelRuntime.login` only re-runs the offline phase; the host then calls `refresh({allowNetwork:true})`. By hand: `/model`, or `pi update`. |

Notes:

- The first-round notes still hold: `pi auth login <provider>` does not accept an extension provider; an empty
  `PI_CODING_AGENT_DIR` is not relevant any more (the package no longer reads pi's agent directory).
- pi's key prompt is a plain text input; a pasted key is visible while typing (accepted risk, README suggests
  `KEYCONNECT_API_KEY` where that matters).
- A stored credential wins over `$X_KEY` by pi's resolve code (`composeApiKeyAuth` / `resolveProviderAuth` read the
  credential first); not exercised separately in this run.
