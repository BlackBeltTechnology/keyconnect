# client/pi-provider

The KeyConnect pi package, published to npm as `@blackbelt-technology/pi-keyconnect` with the release version
(`.github/scripts/set-version.py` stamps `package.json`). One extension, no dependencies, no `node_modules`; pi maps
its host packages (`@earendil-works/pi-ai`, `@earendil-works/pi-coding-agent`, `"*"` peers). Plain TypeScript
loaded by pi (erasable syntax only: no enums, no parameter properties; relative imports end in `.ts`).
Tests, pinned pi and the stack conformance leg: `../pi-provider-tests`. Design: openspec change
`add-pi-provider-package`; spikes `docs/research/spikes/pi-provider-package.md`.

| File | Purpose |
|---|---|
| `LICENSE` | MIT. |
| `README.md` | Install, `/login keyconnect` sign-in or `KEYCONNECT_BASE_URL` + `KEYCONNECT_API_KEY`, generic API key note, limits, errors, how to test. Names the oldest tested pi (equals the pin in `../pi-provider-tests`). |
| `package.json` | Name, `pi.extensions` `./src/index.ts`, `pi-package` keyword, `"*"` peers, `files` (src, README, LICENSE), `publishConfig.access` public. No dependencies; in `set-version.py` `LOCATIONS`. |
| `src/index.ts` | Factory: `pi.registerProvider("keyconnect", { api: "keyconnect", apiKey: "$KEYCONNECT_API_KEY", streamSimple, refreshModels, oauth: { name: "KeyConnect", login, refreshToken, getApiKey } })`. No models, baseUrl, headers, `!` values, network I/O. `refreshToken` returns the credential; `getApiKey` returns `<server>\|<key>`. |
| `src/login.ts` | `login(callbacks)`: `onPrompt` server (placeholder `KEYCONNECT_BASE_URL`, `allowEmpty`, empty -> variable), `normaliseServer`, `onPrompt` key, `GET <server>/v1/models` check (401 -> `LOGIN_REFUSED`, unreachable / not KeyConnect-shaped -> `noServerAt`), `onProgress` "Signed in to KeyConnect at <server>", honours the signal; returns `{ access: key, refresh: "", expires: +100 years, server }`. |
| `src/models.ts` | `/v1/models` -> pi models (`mapModel`: api/provider `keyconnect`, prices 0 when missing, 128000/16384 defaults, `recommendedApi`, `family`, `compat` per family via `compatFor` for chat completions), `serverOf`/`keyOf` (server: `credential.server`, else `KEYCONNECT_BASE_URL`; key: `credential.access`, else `credential.key`), `getModelList` (one `GET /v1/models`, shared with login), `offlineModels` (never throws: stored list, else in-process list, only for the resolved server), `fetchModels` (network phase: 401 -> `KEY_REFUSED`, `persist` publish), `dialectOf` (server+model map, field, `responses`). |
| `src/settings.ts` | `splitKey` (`<server>\|<key>` -> server + bare key; no `http(s)://` prefix -> bare key), `resolveServer`/`tryResolveServer` (`KEYCONNECT_BASE_URL` only), `normaliseServer` (https, http to loopback, strip `/` and `/v1`), fixed texts `NO_KEY`, `NO_SERVER`, `KEY_REFUSED`, `LOGIN_REFUSED`, `noServerAt`. |
| `src/state.ts` | Process-wide state on `globalThis` (`Symbol.for("keyconnect.pi-provider")`): last model list and dialect map, so a reload of the extension in the same process keeps them. |
| `src/stream.ts` | `createStreamSimple(load)`: dispatcher to pi's built-in responses/completions clients (dynamic `@earendil-works/pi-ai/compat` import; missing -> `COMPAT_MISSING`), model copy keeps `api: "keyconnect"`, splits `options.apiKey` (with `\|`: bare key to that server; bare key: `KEYCONNECT_BASE_URL` only, else `NO_SERVER`), chained `onResponse` records status + `x-keyconnect-origin`, ` (KeyConnect)` suffix on a gateway terminal error, exactly one terminal event. `KEYCONNECT_DEBUG=1`: status/origin lines to stderr only. |
