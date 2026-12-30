// The keyconnect API dispatcher: spec "The keyconnect API sends each model to one KeyConnect dialect" and
// "behaves like pi's built-in clients". Design D2, D3. Built-in clients run for real against a local fake.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { withEnv } from "../helpers/env.ts";
import { drain, listed, provider, terminals, userContext, USAGE_ZERO } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { wireModels } from "../helpers/provider.ts";
import { COMPAT_MISSING, createStreamSimple } from "../../../pi-provider/src/stream.ts";
import { NO_KEY, NO_SERVER } from "../../../pi-provider/src/settings.ts";

let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); });
afterEach(async () => { await fake.close(); });

const run = (model: any, options: any = {}, ctx = userContext()) => provider().streamSimple(model, ctx, { apiKey: "kc-stored", ...options });
const posts = () => fake.requests.filter((r) => r.method === "POST");

describe("dialect", () => {
  it("responses is the default: POST /v1/responses with the key as bearer", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const { result } = await drain(run(m["anthropic/claude-sonnet-4-5"]));
    assert.equal(result.stopReason, "stop");
    assert.equal(posts().length, 1);
    assert.equal(posts()[0].path, "/v1/responses");
    assert.equal(posts()[0].headers.authorization, "Bearer kc-stored");
    assert.equal(posts()[0].body.model, "anthropic/claude-sonnet-4-5");
    assert.equal(posts()[0].body.stream, true);
  }));

  it("a family listed for chat completions goes to /v1/chat/completions", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const { result } = await drain(run(m["moonshotai/kimi-k2"]));
    assert.equal(result.stopReason, "stop");
    assert.equal(posts()[0].path, "/v1/chat/completions");
    assert.equal(posts()[0].body.model, "moonshotai/kimi-k2");
  }));

  it("the result keeps api and provider keyconnect and usage", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    for (const id of ["anthropic/claude-sonnet-4-5", "moonshotai/kimi-k2"]) {
      const { result } = await drain(run(m[id]));
      assert.equal(result.api, "keyconnect", id);
      assert.equal(result.provider, "keyconnect", id);
      assert.equal(result.usage.input, 10, id);
      assert.equal(result.usage.output, 5, id);
    }
  }));

  it("a model without a recommended api in the map uses its own field", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const { result } = await drain(run({ ...m["anthropic/claude-sonnet-4-5"], id: "moonshotai/other", recommendedApi: "chat_completions" }));
    assert.equal(result.stopReason, "stop");
    assert.equal(posts()[0].path, "/v1/chat/completions");
  }));

  it("the map decides over a stale model field (recommended API changed since the model was copied)", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    await drain(run({ ...m["moonshotai/kimi-k2"], recommendedApi: "responses" }));
    assert.equal(posts()[0].path, "/v1/chat/completions");
  }));
});

describe("address and key", () => {
  it("requests go to the resolved address, not the listed model's endpoint", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const stale = { ...m["anthropic/claude-sonnet-4-5"], baseUrl: "https://kc.example.com/v1" };
    const { result } = await drain(run(stale));
    assert.equal(result.stopReason, "stop");
    assert.equal(posts().length, 1, "the fake got it, not kc.example.com");
  }));

  it("an address changed after listing is used at once", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const second = await startFake();
    try {
      process.env.KEYCONNECT_BASE_URL = second.url;
      await drain(run(m["anthropic/claude-sonnet-4-5"]));
      assert.equal(posts().length, 0);
      assert.equal(second.requests.filter((r) => r.method === "POST").length, 1);
    } finally { await second.close(); }
  }));

  it("a signed-in key (<server>|<key>) sends the bare key to its own server, whatever the model or variable says", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    process.env.KEYCONNECT_BASE_URL = "https://never.example.com";
    const stale = { ...m["anthropic/claude-sonnet-4-5"], baseUrl: "https://kc.example.com/v1" };
    const { result } = await drain(run(stale, { apiKey: `${fake.url}|kc-signed-in` }));
    assert.equal(result.stopReason, "stop", String(result.errorMessage));
    assert.equal(posts().length, 1);
    assert.equal(posts()[0].headers.authorization, "Bearer kc-signed-in");
  }));

  it("the dialect of a signed-in key follows the model list of that server", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    await drain(run(m["moonshotai/kimi-k2"], { apiKey: `${fake.url}|kc-signed-in` }));
    assert.equal(posts()[0].path, "/v1/chat/completions");
  }));

  it("a bare key goes only to KEYCONNECT_BASE_URL", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const second = await startFake();
    try {
      process.env.KEYCONNECT_BASE_URL = second.url;
      await drain(run(m["anthropic/claude-sonnet-4-5"], { apiKey: "kc-bare" }));
      assert.equal(posts().length, 0);
      assert.equal(second.requests.filter((r) => r.method === "POST")[0].headers.authorization, "Bearer kc-bare");
    } finally { await second.close(); }
  }));

  it("a signed-in key with an invalid server is refused before any request", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const { result } = await drain(run(m["anthropic/claude-sonnet-4-5"], { apiKey: "http://kc.example.com|k" }));
    assert.equal(result.stopReason, "error");
    assert.match(result.errorMessage, /https/);
    assert.equal(posts().length, 0);
  }));

  it("no key: an error result with the no-key text and no request (nothing is read from the variable)", () => withEnv({ KEYCONNECT_API_KEY: "kc-env" }, async () => {
    const m = await listed(fake.url);
    const { events, result } = await drain(run(m["anthropic/claude-sonnet-4-5"], { apiKey: "" }));
    assert.equal(result.stopReason, "error");
    assert.equal(result.errorMessage, NO_KEY);
    assert.equal(terminals(events).length, 1);
    assert.equal(posts().length, 0);
  }));

  it("a bare key without KEYCONNECT_BASE_URL: the no-server error and no request", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    delete process.env.KEYCONNECT_BASE_URL;
    const { result } = await drain(run(m["anthropic/claude-sonnet-4-5"]));
    assert.equal(result.stopReason, "error");
    assert.equal(result.errorMessage, NO_SERVER);
    assert.equal(posts().length, 0);
  }));
});

describe("behaves like the built-in clients", () => {
  it("payload hook: the replaced body is the body sent (both dialects)", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    for (const id of ["anthropic/claude-sonnet-4-5", "moonshotai/kimi-k2"]) {
      let seen: any;
      await drain(run(m[id], { onPayload: (p: any) => { seen = p; return { ...p, user: "replaced-by-hook" }; } }));
      assert.ok(seen && seen.model === id, "hook saw the payload");
      assert.equal(posts().at(-1)?.body.user, "replaced-by-hook", id);
    }
  }));

  it("response hook of the caller is called with status and the gateway origin", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const got: any[] = [];
    await drain(run(m["anthropic/claude-sonnet-4-5"], { onResponse: async (r: any) => { got.push({ status: r.status, origin: r.headers?.["x-keyconnect-origin"] }); } }));
    assert.deepEqual(got, [{ status: 200, origin: "gateway" }]);
  }));

  it("stream-event hook is passed through", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    let n = 0;
    await drain(run(m["anthropic/claude-sonnet-4-5"], { onProviderStreamEvent: async () => { n++; } }));
    assert.ok(n > 0);
  }));

  it("session id and headers are passed through", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    await drain(run(m["anthropic/claude-sonnet-4-5"], { sessionId: "sess-123", headers: { "x-extra": "1" } }));
    assert.equal(posts()[0].headers["x-extra"], "1");
    assert.equal(posts()[0].body.prompt_cache_key, "sess-123");
  }));

  it("every request names pi's session, in both dialects and with caching off", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    for (const id of ["anthropic/claude-sonnet-4-5", "moonshotai/kimi-k2"]) {
      for (const cacheRetention of ["short", "none"]) {
        await drain(run(m[id], { sessionId: "0199-abc", cacheRetention }));
        assert.equal(posts().at(-1)?.headers["session-id"], "0199-abc", `${id} ${cacheRetention}`);
      }
      await drain(run(m[id]));
      assert.equal(posts().at(-1)?.headers["session-id"], undefined, id);
    }
  }));

  it("exactly one terminal event on success", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    for (const id of ["anthropic/claude-sonnet-4-5", "moonshotai/kimi-k2"]) {
      const { events } = await drain(run(m[id]));
      assert.equal(events[0].type, "start");
      assert.equal(terminals(events).length, 1, id);
      assert.equal(events.at(-1).type, "done");
    }
  }));

  it("exactly one terminal event on a refusal and on a dropped connection", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    fake.script = [{ status: 500, body: { error: { message: "boom" } } }];
    let r = await drain(run(m["anthropic/claude-sonnet-4-5"], { maxRetries: 0 }));
    assert.equal(terminals(r.events).length, 1);
    assert.equal(r.result.stopReason, "error");
    await fake.close();
    r = await drain(run(m["anthropic/claude-sonnet-4-5"], { maxRetries: 0 }));
    assert.equal(terminals(r.events).length, 1);
    assert.equal(r.result.stopReason, "error");
    fake = await startFake();
  }));

  it("abort cancels the HTTP request and records an aborted result", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    fake.script = [{ hang: true }];
    const ac = new AbortController();
    const stream = run(m["anthropic/claude-sonnet-4-5"], { signal: ac.signal });
    const done = drain(stream);
    for (let i = 0; i < 100 && fake.requests.filter((r) => r.method === "POST").length === 0; i++) await new Promise((r) => setTimeout(r, 20));
    assert.equal(posts().length, 1, "request reached the server");
    ac.abort();
    const { events, result } = await done;
    assert.equal(result.stopReason, "aborted");
    assert.equal(terminals(events).length, 1);
    for (let i = 0; i < 50 && fake.aborted === 0; i++) await new Promise((r) => setTimeout(r, 20));
    assert.ok(fake.aborted >= 1, "connection closed by the client");
  }));

  it("an already aborted signal ends with one aborted/error terminal and no request", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const ac = new AbortController();
    ac.abort();
    const { events, result } = await drain(run(m["anthropic/claude-sonnet-4-5"], { signal: ac.signal }));
    assert.equal(terminals(events).length, 1);
    assert.ok(result.stopReason === "aborted" || result.stopReason === "error");
    assert.equal(posts().length, 0);
  }));
});

describe("a pi without pi-ai/compat", () => {
  it("every request ends with the update message, one terminal event", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com" }, async () => {
    const stream = createStreamSimple(async () => { throw new Error("Cannot find module '@earendil-works/pi-ai/compat'"); });
    const model = { id: "a/b", api: "keyconnect", provider: "keyconnect", baseUrl: "https://kc.example.com/v1" } as any;
    const { events, result } = await drain(stream(model, userContext(), { apiKey: "kc-stored" } as any));
    assert.equal(result.stopReason, "error");
    assert.equal(result.errorMessage, COMPAT_MISSING);
    assert.equal(terminals(events).length, 1);
    assert.match(COMPAT_MISSING, /KeyConnect needs a pi that provides pi-ai\/compat \(tested on 1\.8\)\. Use that pi, or a KeyConnect pi package release that supports your pi\./);
  }));
});
