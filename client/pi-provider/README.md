# @blackbelt-technology/pi-keyconnect

KeyConnect as a provider in [pi](https://pi.dev). It lists the models your KeyConnect key can reach, with their
context windows and prices, and sends each request to KeyConnect over the dialect that works for that model. It
needs no secret beyond one KeyConnect API key.

**Oldest tested pi: pi 1.8.0** (`@earendil-works/pi-coding-agent` and `@earendil-works/pi-ai`). Newer 1.x versions
are expected to work; a pi without `@earendil-works/pi-ai/compat` registers the provider but every request says so.

## Install

```sh
pi install npm:@blackbelt-technology/pi-keyconnect
```

From a KeyConnect checkout: `pi install ./client/pi-provider`.

If you used the manual `models.json` block before (a provider named `keyconnect`), remove that entry (the website
now calls its replacement `keyconnect-manual`): pi shows the old entry's model until the first refresh. Start a
**new conversation** after switching: earlier turns were stored under another API id, so pi drops their thinking
blocks when it replays them.

## Sign in

1. In pi, run `/login keyconnect`, choose **Sign in with an account** and pick **KeyConnect**. Enter the server
   address (the `https://…` address, with or without `/v1`; an empty answer takes `KEYCONNECT_BASE_URL`).
2. Pick how to sign in:
   - **Sign in with the browser** (first): pi shows a code and the address `<server>/device`. Open it in a browser,
     sign in to KeyConnect as usual, type the code and click **Approve**. KeyConnect creates an API key named
     "pi on <this computer>" (listed and revocable on the **API access** page) and pi receives it. **Deny**, or 10
     minutes without an answer, ends the sign-in ("KeyConnect sign-in was not approved." / "The KeyConnect code
     expired. Run /login keyconnect again."). Only approve a code you started yourself.
   - **Paste an API key**: create a key on the **API access** page and paste it. pi's own prompt shows what you type.

   Either way pi checks the key against `/v1/models`, stores key and address as one credential in
   `~/.pi/agent/auth.json` and says "Signed in to KeyConnect at <server>". The sign-in opens no browser and no local
   port itself, so it works the same in a terminal over SSH and in the pi-agent-dashboard's package sign-in.
3. pi lists your models under `keyconnect/…` after the refresh that follows the sign-in; `/model` refreshes the
   list on demand (so does `pi update`). pi keeps the list, so `pi -p` and `pi --list-models` see it from the
   next run on.

Or skip the sign-in and set two environment variables: `KEYCONNECT_BASE_URL` (the `https://…` address) and
`KEYCONNECT_API_KEY`. A stored sign-in wins over the variables.

The address must be `https` (plain `http` only to `localhost`, `127.0.0.1` or `[::1]`, for a local test stack).

pi's generic **Sign in with an API key** method also works, but it stores the key without an address, so it needs
`KEYCONNECT_BASE_URL`. Prefer **KeyConnect**. (`pi auth login keyconnect` does not work for extension providers in
pi 1.8.)

A key from the **KeyConnect** sign-in is sent only to the address stored with it; any other key only to
`KEYCONNECT_BASE_URL`, whatever the stored model list says. Another extension that reads the resolved `keyconnect` key
gets `<server>|<key>`: pass it back to this provider as is; sending it upstream yourself gets a 401.

## What it sends where

Each model has a recommended API in KeyConnect's `/v1/models`: `responses` (the default) goes to `/v1/responses` through
pi's built-in OpenAI Responses client; `chat_completions` goes to `/v1/chat/completions` through pi's built-in
chat completions client, with the reasoning settings of the model's family. KeyConnect lists a family for chat
completions only when that family fails its responses conformance run.

That rule covers models served by the providers the family's run uses. A model served through an aggregator provider
is not measured by any run, so it always uses `responses`.

A refusal that KeyConnect itself issues (HTTP header `x-keyconnect-origin: gateway`, for example "no room in your
group") keeps the message pi's client gives and ends with ` (KeyConnect)`, so you can tell it from a model provider's
own error. pi retries or not exactly as it would without the suffix. A key KeyConnect refuses at refresh says to
create a new key on the API access page.

Known limits: if the recommended API of a model changes in the middle of a conversation, the earlier thinking blocks
are not replayed on the new API; the conversation continues.

## Errors you may see

| Message | Meaning |
|---|---|
| `KeyConnect: no API key. …` | No key reached the provider. |
| `KeyConnect: no server address. …` | A key stored without an address and `KEYCONNECT_BASE_URL` unset. Run `/login keyconnect`. |
| `KeyConnect: the server address must use https …` | Plain `http` to a host that is not `localhost`/`127.0.0.1`/`[::1]`. |
| `KeyConnect: the key was refused. …` | The model list answered HTTP 401: the key is revoked or wrong. Run `/login keyconnect` with a new key. |
| `No KeyConnect server at …` | The sign-in could not reach a KeyConnect server at that address. |
| `KeyConnect refused the key. …` | The sign-in's key check answered HTTP 401. |

`KEYCONNECT_DEBUG=1` prints one line per response (status and origin) to stderr. It never prints the key, a request
or a response body.

## Test it

The package has no dependencies. Its tests and the stack conformance leg live in `client/pi-provider-tests`, which pins
pi 1.8.0 (the oldest tested pi above):

```sh
npm ci --prefix client/pi-provider-tests
npm test --prefix client/pi-provider-tests    # unit tests: real pi model registry, a local fake server, the pi CLI install check

# conformance leg: every family through the package against the docker test stack (slot 3 here)
eval "$(ops/test-stack.sh env 3)"; ops/test-stack.sh 3 up --build
KC_STACK_UP=1 npm run conformance --prefix client/pi-provider-tests
ops/test-stack.sh 3 down
```

The install check by hand, with the pinned pi, into a clean agent directory:

```sh
export PI_CODING_AGENT_DIR=$(mktemp -d)
client/pi-provider-tests/node_modules/.bin/pi install ./client/pi-provider
client/pi-provider-tests/node_modules/.bin/pi list
```

pi's own start refreshes models in the background, so models appear after the first interactive start or `/model`;
`pi -p` and `pi --list-models` use the list persisted by an earlier start.
