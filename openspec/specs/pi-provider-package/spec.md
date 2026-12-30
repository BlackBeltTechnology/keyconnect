# pi-provider-package Specification

## Purpose
Defines the KeyConnect pi package: how it registers the `keyconnect` provider in pi, how it maps the KeyConnect
API per model, how the user signs in with a KeyConnect API key, where its models, key and server address come
from, and how it is published and installed.

## Requirements

### Requirement: One installable pi package
KeyConnect SHALL ship one pi package from `client/pi-provider/`, published to npm as `@blackbelt-technology/pi-keyconnect` with the KeyConnect release version (see `release-deployment`). Its `package.json` SHALL declare the extension under `pi.extensions` and list pi's host packages only as `"*"` peer dependencies, bundling none. Its README SHALL name the oldest tested pi.

#### Scenario: Install from npm
- **WHEN** a user runs `pi install npm:@blackbelt-technology/pi-keyconnect` and starts pi
- **THEN** pi lists the provider `keyconnect` and reports no duplicate host package warning

#### Scenario: Install from a local path
- **WHEN** a developer runs `pi install ./client/pi-provider` from a KeyConnect checkout and starts pi
- **THEN** pi lists the provider `keyconnect`

### Requirement: Provider registered with pi's provider configuration
The package SHALL register exactly one provider named `keyconnect` (display name "KeyConnect") with pi's provider
configuration form (`pi.registerProvider(name, config)`), with API id `keyconnect`, its own stream function, a model
refresh and an `oauth` sign-in named "KeyConnect". It SHALL register the key `$KEYCONNECT_API_KEY` only when
`KEYCONNECT_API_KEY` or `KEYCONNECT_BASE_URL` is set, because pi and the pi-agent-dashboard then also offer a generic
"API key" sign-in that stores a key without the server address. The factory SHALL do no network I/O and SHALL register
no models; models come only from the model refresh.

#### Scenario: Provider listed
- **WHEN** pi starts with the package installed and neither variable set
- **THEN** pi lists the provider and `/login keyconnect` offers only "KeyConnect"

#### Scenario: Dashboard provider settings
- **WHEN** the dashboard loads the package and neither variable is set
- **THEN** its provider page lists "KeyConnect", not set up, needing a sign-in, with "KeyConnect" as the only method

#### Scenario: Variables set
- **WHEN** pi starts with `KEYCONNECT_BASE_URL` or `KEYCONNECT_API_KEY` set
- **THEN** pi also offers its generic "API key" method and resolves `KEYCONNECT_API_KEY`

#### Scenario: First start without a key
- **WHEN** pi starts with the package and nothing stored for `keyconnect`
- **THEN** the provider is registered without models and pi starts normally

### Requirement: Sign in with /login keyconnect
The "KeyConnect" sign-in SHALL ask for the server address (when `KEYCONNECT_BASE_URL` is set the question and the
placeholder show that address and an empty answer takes it; otherwise an answer is required), then offer two
ways through one select prompt: "Sign in with the browser" (first, the default) and "Paste an API key". The browser way
SHALL use the server's device sign-in ("Device sign-in creates a named API key"): it reports the verification address
and user code through pi's device-code callback, polls until the user approves, and receives a new API key named after
the computer. The paste way SHALL ask for an API key from the server's API access page, as a `secret` prompt (masked where the host
masks secrets). Both SHALL check the key with
`GET /v1/models` before storing anything and SHALL store key and address as one `keyconnect` credential that pi never
refreshes. The sign-in SHALL use only pi's OAuth login callbacks (`onSelect`, `onPrompt`, `onDeviceCode`,
`onProgress`, `signal`), SHALL NOT open a browser or a local listener itself, and SHALL NOT use `onAuth` with a
non-`https:` URL, so pi's `/login`, the pi-agent-dashboard package sign-in (select, secret, device_code steps) and
headless terminals all work the same way.

#### Scenario: Browser sign-in
- **WHEN** the user runs `/login keyconnect`, picks "KeyConnect", enters `https://kc.example.com`, picks "Sign in with the browser", opens the shown address, signs in and approves "pi on work-laptop"
- **THEN** pi shows "Signed in to KeyConnect at https://kc.example.com", stores a new key named "pi on work-laptop" with the address, and the key is listed on the user's API access page

#### Scenario: Signed in
- **WHEN** the user picks "Paste an API key" and pastes a key from the API access page
- **THEN** pi shows "Signed in to KeyConnect at https://kc.example.com", stores key and address, and lists the user's models after the next model refresh

#### Scenario: Sign-in in the pi-agent-dashboard
- **WHEN** the user starts the KeyConnect package sign-in from the dashboard's provider page
- **THEN** the dashboard shows the address and server questions, the method select and then the device code with its link, and stores the credential when the user approves, with no KeyConnect-specific dashboard code

#### Scenario: Approval denied or expired
- **WHEN** the user clicks "Deny" on the approval page, or the code expires after 10 minutes
- **THEN** the sign-in ends with "KeyConnect sign-in was not approved." or "The KeyConnect code expired. Run /login keyconnect again." and nothing is stored

#### Scenario: Key refused
- **WHEN** `GET /v1/models` answers HTTP 401 for the pasted key
- **THEN** the sign-in ends with "KeyConnect refused the key. Create a new key on the API access page." and nothing is stored

#### Scenario: Not a KeyConnect server
- **WHEN** the address is unreachable, refuses TLS or does not answer `/v1/models` as KeyConnect
- **THEN** the sign-in ends with "No KeyConnect server at <address>" and nothing is stored

#### Scenario: Cancelled sign-in
- **WHEN** the user cancels or aborts the sign-in while the device code is shown
- **THEN** polling stops, nothing is stored, and the pending approval on the server expires unused

#### Scenario: Generic API key method
- **WHEN** the user picks pi's generic "API key" method instead
- **THEN** pi stores the key without an address, which works only with `KEYCONNECT_BASE_URL`

### Requirement: Key sources
The key SHALL come from the stored `keyconnect` credential (the "KeyConnect" sign-in or pi's generic API key), else from `KEYCONNECT_API_KEY`, as pi resolves it. No key, provider header or model header SHALL start with `!`.

#### Scenario: Environment key
- **WHEN** pi starts with `KEYCONNECT_API_KEY` and `KEYCONNECT_BASE_URL` set and nothing stored
- **THEN** the provider uses that key and address

#### Scenario: Stored sign-in wins
- **WHEN** a "KeyConnect" sign-in is stored and `KEYCONNECT_API_KEY` holds another key
- **THEN** the stored key and its address are used

### Requirement: Server address sources
The server address SHALL come from the stored "KeyConnect" sign-in when one exists, else from `KEYCONNECT_BASE_URL`; a persisted model list SHALL never supply it. Without an address the network phase of a refresh and every request SHALL fail with "KeyConnect: no server address. Run /login keyconnect or set KEYCONNECT_BASE_URL."

#### Scenario: Address rules
- **WHEN** an address is entered or read
- **THEN** it must use `https` (or `http` to `localhost`, `127.0.0.1` or `[::1]`), a trailing `/` or `/v1` is removed and any other path is refused

#### Scenario: Address copied from the API access page
- **WHEN** `KEYCONNECT_BASE_URL` is `https://kc.example.com/v1`
- **THEN** the address `https://kc.example.com` is used

#### Scenario: Key without an address
- **WHEN** a key stored by pi's generic API key method is there, `KEYCONNECT_API_KEY` is set, `KEYCONNECT_BASE_URL` is unset and a list for `https://kc.example.com` was persisted before
- **THEN** the refresh fails with the no-server error and sends the key nowhere

#### Scenario: Key without an address and no variable
- **WHEN** such a key is stored and neither variable is set
- **THEN** pi ignores it, lists no model and sends it nowhere

#### Scenario: Local test stack
- **WHEN** `KEYCONNECT_BASE_URL` is `http://localhost:8080`
- **THEN** that address is used

#### Scenario: Plain http refused
- **WHEN** `KEYCONNECT_BASE_URL` is `http://kc.example.com`
- **THEN** nothing is fetched and the error names the `https` requirement

### Requirement: The key goes only to its server
A key from a stored "KeyConnect" sign-in SHALL be sent only to the address stored with it, and any other key only to `KEYCONNECT_BASE_URL`, in every process using the credential and whatever endpoint the listed models carry.

#### Scenario: New sign-in to another server
- **WHEN** the user signs in to `https://kc2.example.com` while models listed from `https://kc.example.com` are still in use
- **THEN** requests go to `https://kc2.example.com` and the next refresh replaces the list

### Requirement: The keyconnect API sends each model to one KeyConnect dialect
For each request the stream function SHALL use the model's recommended API from the model list: `chat_completions` sends it to `/v1/chat/completions` through pi's built-in chat completions client, anything else to `/v1/responses` through pi's built-in responses client.

#### Scenario: Default over responses
- **WHEN** pi sends a request for `anthropic/claude-sonnet-4-5` whose recommended API is `responses`
- **THEN** the request goes to `https://<server>/v1/responses` in the shape pi's built-in responses client sends

#### Scenario: Family listed for chat completions
- **WHEN** the model list recommends `chat_completions` for a Kimi model and pi sends a request for it
- **THEN** the request goes to `https://<server>/v1/chat/completions`

### Requirement: The keyconnect API behaves like pi's built-in clients
The stream function SHALL pass the bare key (see "The key goes only to its server"), pi's headers, payload, response and stream-event hooks, the abort signal, the session id and usage through to the built-in client unchanged, SHALL call the caller's response hook before its own, and SHALL end every stream with exactly one `done` or `error`.

#### Scenario: Payload hook sees the request
- **WHEN** an extension replaces the provider payload of a `keyconnect` request
- **THEN** the replaced body is the body sent to KeyConnect

#### Scenario: Key reaches KeyConnect
- **WHEN** pi sends a `keyconnect` request with a stored key
- **THEN** the request carries that key as `Authorization: Bearer <key>`

#### Scenario: Abort
- **WHEN** the user aborts a running `keyconnect` request
- **THEN** the HTTP request is cancelled and pi records an aborted result

### Requirement: KeyConnect refusals are labelled, not reworded
When the response that produced the terminal error, as reported to `onResponse`, carries `x-keyconnect-origin: gateway` (transports that report no headers get no label), the error SHALL keep the built-in client's message and append ` (KeyConnect)`, so pi's retry and overflow classification of that message is unchanged. Any other model error SHALL pass through unchanged.

#### Scenario: Headers not reported
- **WHEN** pi's client reports no response headers for a failed request
- **THEN** the error passes through unlabelled and unchanged

#### Scenario: Error without the gateway header
- **WHEN** a model request fails with HTTP 401 and no `x-keyconnect-origin` header
- **THEN** pi shows the built-in client's message unchanged

#### Scenario: Gateway refusal
- **WHEN** KeyConnect answers HTTP 429 with a `keyconnect_no_room` error and `x-keyconnect-origin: gateway`
- **THEN** pi shows the built-in client's message followed by ` (KeyConnect)` and retries or not exactly as it would for the unlabelled message

### Requirement: A refused key on refresh asks for a new sign-in
A model refresh answered with HTTP 401 SHALL fail with "KeyConnect: the key was refused. Run /login keyconnect with a new key from the API access page.", leaving the models already listed in place.

#### Scenario: Revoked key on refresh
- **WHEN** a model refresh calls `/v1/models` with a revoked key and gets HTTP 401
- **THEN** the refresh fails with that text and the models already listed stay

### Requirement: Models come from the caller's model list
The model refresh SHALL map `GET /v1/models` for the caller's key to pi models, each with `api: "keyconnect"` and `provider: "keyconnect"` set explicitly: provider-prefixed id (also the display name), conformance family key when given, context window, max output, input, output, cache read and cache write prices, reasoning flag, `text`/`image` input types, recommended API and the server's `/v1` address as endpoint. With network it SHALL publish the list for persistence.

#### Scenario: Refreshed model is routable
- **WHEN** a refreshed model is used for a request through pi's model registry (not by calling the stream function directly)
- **THEN** pi routes it to the `keyconnect` stream function

#### Scenario: Refresh adds a new model
- **WHEN** the caller's group gains an account that serves `google/gemini-2.5-pro` and pi refreshes models
- **THEN** `keyconnect/google/gemini-2.5-pro` is listed with the context window and reasoning flag from `/v1/models`

#### Scenario: Offline start keeps the last list
- **WHEN** pi starts while the server is unreachable and a list was persisted before
- **THEN** pi lists the persisted models without waiting on the network

#### Scenario: Chat completions model keeps its reasoning format
- **WHEN** `/v1/models` recommends `chat_completions` for a model of family `kimi`
- **THEN** the pi model carries that family's pi compatibility settings (thinking format), so reasoning is requested and returned

#### Scenario: Missing prices
- **WHEN** `/v1/models` lists a model without input or output prices
- **THEN** the pi model's costs are 0

#### Scenario: Unknown limits
- **WHEN** `/v1/models` lists a model with no context window and no max output
- **THEN** pi lists it with context window 128000 and max output 16384

#### Scenario: Missing cache prices
- **WHEN** `/v1/models` lists a model without cache prices
- **THEN** the pi model's cache read and cache write costs are 0

#### Scenario: Other input types dropped
- **WHEN** `/v1/models` lists input types `text`, `image` and `pdf`
- **THEN** the pi model's input is `text` and `image`

### Requirement: Refresh without network or on failure
The offline phase of a refresh (no network) SHALL never fail: it SHALL return the persisted list, else the in-process list, else no models. A network refresh that fails SHALL fail, leaving the list the offline phase returned.

#### Scenario: First refresh after sign-in
- **WHEN** a refresh runs right after the first sign-in, with nothing persisted and nothing in memory
- **THEN** the offline phase returns no models without failing and the network phase lists the user's models

#### Scenario: First network refresh fails
- **WHEN** nothing is persisted or in memory and the first network refresh fails
- **THEN** no models are listed and the refresh error is reported

#### Scenario: Refresh during an outage
- **WHEN** a network refresh hits a KeyConnect 503
- **THEN** the network phase fails and the models already listed stay

### Requirement: Models survive a provider reload in the same process
The package SHALL keep the last mapped model list in memory for the life of the process, outside the module (so a reload of the extension sees it), and an offline refresh SHALL return it when no persisted list exists.

#### Scenario: Extension reloaded
- **WHEN** the host reloads extensions in the same process and nothing is persisted
- **THEN** the offline refresh after registration returns the models listed before the reload

### Requirement: A stored list from another server is dropped
A persisted or in-process model list whose endpoint differs from the resolved server SHALL be dropped by the refresh, not returned.

#### Scenario: Server variable changed while offline
- **WHEN** the resolved server differs from the persisted list's endpoint
- **THEN** the refresh lists no models from that list

### Requirement: The package handles no secret beyond its key
The package SHALL NOT log the key, request bodies or responses and SHALL NOT write them to any file itself; the key is stored only by pi in its credential store, like any pi provider key. It SHALL send the key only to the configured server and SHALL NOT open a local listener.

#### Scenario: Debug output
- **WHEN** pi runs with debug logging and a `keyconnect` request fails
- **THEN** the package's own log lines contain the HTTP status and origin but not the key or the request body

### Requirement: Device sign-in creates a named API key
The server SHALL offer a device sign-in for tools: `POST /api/device/start` returns a user code, the verification
address `<server>/device` and a 10-minute expiry; `POST /api/device/poll` answers "pending", "denied", "expired" or,
once, the new key. After the approval the next poll SHALL receive one API key named "<client> on <device>" for the user
in their home group, created then through the API access page's key path and audited.

#### Scenario: Approve
- **WHEN** Ana opens `https://kc.example.com/device`, signs in, types code "WDJB-MJHT" from pi, sees "pi on work-laptop" and clicks Approve
- **THEN** the next poll returns a new key named "pi on work-laptop", a second poll answers "expired", and the audit log has "API key created (device sign-in)"

#### Scenario: Abandoned approval
- **WHEN** Ana approves a code and the tool never polls again
- **THEN** no key is created, and the code expires after 10 minutes

#### Scenario: Name already taken
- **WHEN** Ana already has a key "pi on work-laptop" and approves another sign-in from that computer
- **THEN** the new key is named "pi on work-laptop (2)"

#### Scenario: Verification address on another host
- **WHEN** a server's start answer names a verification address on another host
- **THEN** pi shows `<server>/device` instead

#### Scenario: Member without a group
- **WHEN** a signed-in user without a home group opens the verification page
- **THEN** the page says "You need an invite to join KeyConnect. Ask a group admin for an invite link." and no key is created

#### Scenario: Local server
- **WHEN** pi signs in to `http://localhost:8480`
- **THEN** the verification address is `http://localhost:8480/device`

### Requirement: Device approval resists phishing
On the verification page the person SHALL type the code shown in their tool (a link never fills it in), the page SHALL
say "Only approve if you started this sign-in yourself, in a tool on your own computer" and show when and from which IP
address the request started, and Approve SHALL be a CSRF-protected browser write.

#### Scenario: Link from someone else
- **WHEN** an attacker sends Ana a link `https://kc.example.com/device?code=WDJB-MJHT`
- **THEN** the page does not fill in the code, shows the warning, and approving needs the code typed from Ana's own tool

### Requirement: Device codes are single-use and hard to guess
Device and user codes SHALL be random, single-use and valid 10 minutes; only their hashes are stored. Code entry SHALL
be rate limited per address.

#### Scenario: Guessing codes
- **WHEN** one address submits 10 wrong codes within a minute
- **THEN** further attempts from it answer HTTP 429 with `Retry-After`

### Requirement: Every request names its pi session
The package SHALL send pi's session id as the header `session-id` on every model request, in both dialects and whatever cache setting pi uses. Without a session id it SHALL send no such header.

#### Scenario: Chat Completions model
- **WHEN** pi with session "0199-abc" asks a model whose recommended API is Chat Completions
- **THEN** the request carries `session-id` "0199-abc"

#### Scenario: Two sessions with the same first message
- **WHEN** two pi sessions both start with "hi" on an OpenCode Go model
- **THEN** OpenCode receives two different `x-opencode-session` values
