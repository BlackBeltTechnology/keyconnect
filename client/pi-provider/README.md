# @blackbelt-technology/pi-keyconnect

Use your [KeyConnect](https://github.com/BlackBeltTechnology/keyconnect#readme) models in [pi](https://pi.dev) and
[pi-agent-dashboard](https://github.com/BlackBeltTechnology/pi-agent-dashboard).

```sh
pi install npm:@blackbelt-technology/pi-keyconnect
```

## Sign in

**In pi-agent-dashboard**

1. Open **Settings > Providers**. Under **From packages**, click **Needs setup** on **KeyConnect**, then **Sign In**.
2. Enter your KeyConnect server address (`https://…`).
3. Pick **Sign in with the browser**, open the shown link, type the code and click **Approve**.

**In pi (terminal)**

1. Run `/login keyconnect`. If pi asks for a method, pick **Sign in with an account**.
2. Enter your server address and pick **Sign in with the browser**. Approve the code on `<server>/device`.
3. Run `/model` and pick a model.

Only approve a code you started yourself.

## Details

**Browser sign-in.** KeyConnect creates an API key named "pi on <this computer>" and pi receives it. You see it on the
**API access** page and can revoke it there. **Deny**, or 10 minutes without an answer, ends the sign-in ("KeyConnect
sign-in was not approved." / "The KeyConnect code expired. Run /login keyconnect again.").

**Paste an API key** instead: create a key on the **API access** page and paste it. The dashboard masks it; pi's
terminal prompt shows what you type.

Either way pi checks the key against `/v1/models` and stores key and address as one credential in
`~/.pi/agent/auth.json`. The sign-in opens no browser and no local port, so it also works over SSH.

**Server address.** With `KEYCONNECT_BASE_URL` set, the address question shows it and an empty answer takes it. The
address must be `https` (plain `http` only to `localhost`, `127.0.0.1` or `[::1]`).

**Environment instead of sign-in.** Set `KEYCONNECT_BASE_URL` and `KEYCONNECT_API_KEY`. A stored sign-in wins over
the variables. Only when one of the two variables is set, pi also offers its generic **API key** method; it stores the
key without an address, so it needs `KEYCONNECT_BASE_URL`. (`pi auth login keyconnect` does not work for extension
providers in pi 1.8.)

**Sign out.** `/logout keyconnect`, or **Edit > Sign Out** in the dashboard, removes the key from this computer. To
end it on the server, revoke it on the **API access** page.

**Model list.** It updates after the sign-in; `/model`, `pi update` or the dashboard's **Refresh models** update it
later. pi keeps the list, so `pi -p` and `pi --list-models` see it. The dashboard row can say "0 models" after the
sign-in although the models work; **Refresh models** updates the count.

A key from the **KeyConnect** sign-in is sent only to the address stored with it; any other key only to
`KEYCONNECT_BASE_URL`. Another extension that reads the resolved `keyconnect` key gets `<server>|<key>`: pass it back
to this provider as is; sending it upstream yourself gets a 401.

**Oldest tested pi: pi 1.8.0** (`@earendil-works/pi-coding-agent` and `@earendil-works/pi-ai`). Newer 1.x versions
are expected to work; a pi without `@earendil-works/pi-ai/compat` registers the provider but every request says so.

From a KeyConnect checkout: `pi install ./client/pi-provider`.

If you used the manual `models.json` block before (a provider named `keyconnect`), remove that entry (the website
now calls its replacement `keyconnect-manual`): pi shows the old entry's model until the first refresh. Start a
**new conversation** after switching: earlier turns were stored under another API id, so pi drops their thinking
blocks when it replays them.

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
