// refreshModels: spec "Models come from the caller's model list", "Refresh without network or on failure",
// "A stored list from another server is dropped", "Models survive a provider reload in the same process",
// "A refused key on refresh asks for a new key". Design D3, D4.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { withEnv } from "../helpers/env.ts";
import { provider, refreshCtx, wireModels } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { KEY_REFUSED, NO_KEY, NO_SERVER } from "../../../pi-provider/src/settings.ts";

let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); });
afterEach(async () => { await fake.close(); });

const net = (extra: Record<string, unknown> = {}) => refreshCtx({ credential: { type: "api_key", key: "kc-stored" }, ...extra });
const byId = (models: any[], id: string) => models.find((m) => m.id === id);

describe("network refresh maps /v1/models", () => {
  it("maps every field", () => withEnv({ KEYCONNECT_BASE_URL: "" }, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const { ctx, published } = net();
    const models = await provider().refreshModels(ctx);
    assert.equal(models.length, 4);
    const m = byId(models, "anthropic/claude-sonnet-4-5");
    assert.equal(m.api, "keyconnect");
    assert.equal(m.provider, "keyconnect");
    assert.equal(m.name, "anthropic/claude-sonnet-4-5");
    assert.equal(m.baseUrl, `${fake.url}/v1`);
    assert.equal(m.contextWindow, 200000);
    assert.equal(m.maxTokens, 64000);
    assert.deepEqual(m.cost, { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 });
    assert.equal(m.reasoning, true);
    assert.deepEqual(m.input, ["text", "image"]);
    assert.equal(m.recommendedApi, "responses");
    assert.equal(m.family, "claude");
    assert.equal(m.compat, undefined);
    assert.equal(m.headers, undefined);
    assert.ok(published.length === 1 && published[0].persist.models.length === 4, "publishes the list for persistence");
  }));

  it("sends the stored key as bearer and calls /v1/models", () => withEnv({ KEYCONNECT_BASE_URL: "" }, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(net().ctx);
    assert.equal(fake.requests.length, 1);
    assert.equal(fake.requests[0].path, "/v1/models");
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-stored");
  }));

  it("the key pi resolved (a generic API key or the variable) is the bare key", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(refreshCtx({ credential: { type: "api_key", key: "kc-env" } }).ctx);
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-env");
  }));

  it("a sign-in credential: server from the credential, key from access (the variable is ignored)", () => withEnv({ KEYCONNECT_BASE_URL: "https://other.example.com" }, async () => {
    const { ctx } = refreshCtx({ credential: { type: "oauth", access: "kc-signed-in", refresh: "", expires: 1, server: fake.url } });
    const models = await provider().refreshModels(ctx);
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-signed-in");
    assert.equal(models[0].baseUrl, `${fake.url}/v1`);
  }));

  it("access wins over key when both are present", () => withEnv({}, async () => {
    await provider().refreshModels(refreshCtx({ credential: { type: "oauth", access: "kc-access", key: "kc-key", server: fake.url } }).ctx);
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-access");
  }));

  it("the credential's server wins over KEYCONNECT_BASE_URL, a bare key goes to the variable's server", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = "https://never.example.com";
    const { ctx } = refreshCtx({ credential: { type: "oauth", access: "k", server: fake.url } });
    assert.equal((await provider().refreshModels(ctx)).length, 4);
    process.env.KEYCONNECT_BASE_URL = fake.url;
    assert.equal((await provider().refreshModels(net().ctx)).length, 4);
  }));

  it("chat_completions model carries its family's compat (thinking format)", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const models = await provider().refreshModels(net().ctx);
    const kimi = byId(models, "moonshotai/kimi-k2");
    assert.equal(kimi.recommendedApi, "chat_completions");
    assert.equal(kimi.family, "kimi");
    assert.equal(kimi.compat.thinkingFormat, "openai");
    assert.equal(kimi.compat.supportsReasoningEffort, false);
    assert.equal(kimi.compat.maxTokensField, "max_tokens");
    assert.equal(byId(models, "anthropic/claude-sonnet-4-5").compat, undefined, "responses models get no compat");
  }));

  it("each conformance family has a chat completions compat", async () => {
    const { compatFor } = await import("../../../pi-provider/src/models.ts");
    for (const family of ["claude", "openai", "gemini", "deepseek", "kimi", "glm", undefined, "unknown"]) {
      const c = compatFor(family);
      assert.ok(c && typeof c.thinkingFormat === "string", String(family));
    }
    assert.equal(compatFor("glm").thinkingFormat, "zai");
    assert.equal(compatFor("deepseek").thinkingFormat, "deepseek");
  });

  it("missing prices are 0, missing cache prices are 0", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const models = await provider().refreshModels(net().ctx);
    assert.deepEqual(byId(models, "acme/bare-model").cost, { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 });
    assert.deepEqual(byId(models, "google/gemini-2.5-pro").cost, { input: 1.25, output: 10, cacheRead: 0, cacheWrite: 0 });
    assert.deepEqual(byId(models, "moonshotai/kimi-k2").cost, { input: 0.6, output: 2.5, cacheRead: 0.15, cacheWrite: 0 });
  }));

  it("unknown limits default to 128000 and 16384, recommended api to responses", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const m = byId(await provider().refreshModels(net().ctx), "acme/bare-model");
    assert.equal(m.contextWindow, 128000);
    assert.equal(m.maxTokens, 16384);
    assert.equal(m.recommendedApi, "responses");
    assert.equal(m.reasoning, false);
  }));

  it("other input types are dropped", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    assert.deepEqual(byId(await provider().refreshModels(net().ctx), "anthropic/claude-sonnet-4-5").input, ["text", "image"]);
  }));

  it("a refreshed model gains a new account's model", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const body = JSON.parse(wireModels);
    body.data.push({ id: "google/gemini-3", reasoning: true, context_window: 100, input_types: ["text"], recommended_api: "responses" });
    fake.models = body;
    const m = byId(await provider().refreshModels(net().ctx), "google/gemini-3");
    assert.equal(m.contextWindow, 100);
    assert.equal(m.reasoning, true);
  }));
});

describe("network refresh failures", () => {
  it("no key: fails with the no-key text and sends no request", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await assert.rejects(provider().refreshModels(refreshCtx().ctx), { message: NO_KEY });
    assert.equal(fake.requests.length, 0);
  }));
  it("no key with an empty stored credential key", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await assert.rejects(provider().refreshModels(refreshCtx({ credential: { type: "api_key", key: "" } }).ctx), { message: NO_KEY });
    assert.equal(fake.requests.length, 0);
  }));
  it("no address: fails with the no-server text, the key goes nowhere, even with a persisted list", () => withEnv({}, async () => {
    const stored = { models: [{ id: "x/y", baseUrl: "https://kc.example.com/v1", api: "keyconnect", provider: "keyconnect" }] };
    await assert.rejects(provider().refreshModels(net({ stored }).ctx), { message: NO_SERVER });
    assert.equal(fake.requests.length, 0);
  }));
  it("plain http to another host: nothing is fetched", () => withEnv({ KEYCONNECT_BASE_URL: "http://kc.example.com" }, async () => {
    await assert.rejects(provider().refreshModels(net().ctx), /https/);
    assert.equal(fake.requests.length, 0);
  }));
  it("401: fails with the new-key text; nothing published", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    fake.modelsStatus = 401;
    const { ctx, published } = net();
    await assert.rejects(provider().refreshModels(ctx), { message: KEY_REFUSED });
    assert.equal(published.length, 0);
  }));
  it("503: fails, nothing published, no body in the message", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    fake.modelsStatus = 503;
    const { ctx, published } = net();
    await assert.rejects(provider().refreshModels(ctx), (e: Error) => /503/.test(e.message) && !/refused/.test(e.message));
    assert.equal(published.length, 0);
  }));
  it("a refused refresh keeps the list the offline phase returned", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const p = provider();
    const first = await p.refreshModels(net().ctx);
    assert.equal(first.length, 4);
    fake.modelsStatus = 401;
    await assert.rejects(p.refreshModels(net().ctx));
    const offline = await p.refreshModels(refreshCtx({ allowNetwork: false }).ctx);
    assert.equal(offline.length, 4, "in-process list stays");
  }));
  it("honours the abort signal", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const ac = new AbortController();
    ac.abort();
    await assert.rejects(provider().refreshModels(net({ signal: ac.signal }).ctx));
    assert.equal(fake.requests.length, 0);
  }));
  it("a malformed body fails without listing anything", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    fake.models = { nothing: true };
    const { ctx, published } = net();
    await assert.rejects(provider().refreshModels(ctx), /KeyConnect/);
    assert.equal(published.length, 0);
  }));
});

describe("offline phase never throws", () => {
  const offline = (extra: Record<string, unknown> = {}) => refreshCtx({ allowNetwork: false, ...extra }).ctx;
  const stored = (base: string) => ({ models: [{ id: "anthropic/old", name: "anthropic/old", api: "keyconnect", provider: "keyconnect", baseUrl: `${base}/v1`, reasoning: false, input: ["text"], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: 1, maxTokens: 1, recommendedApi: "chat_completions" }] });

  it("fresh install: no models, no error", () => withEnv({}, async () => {
    assert.deepEqual(await provider().refreshModels(offline()), []);
  }));
  it("returns the persisted list of the resolved server", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com" }, async () => {
    const list = await provider().refreshModels(offline({ stored: stored("https://kc.example.com") }));
    assert.deepEqual(list.map((m: any) => m.id), ["anthropic/old"]);
  }));
  it("drops a persisted list from another server", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc2.example.com" }, async () => {
    assert.deepEqual(await provider().refreshModels(offline({ stored: stored("https://kc.example.com") })), []);
  }));
  it("without any address it lists nothing and does not throw, even with a persisted list", () => withEnv({}, async () => {
    assert.deepEqual(await provider().refreshModels(offline({ stored: stored("https://kc.example.com") })), []);
  }));
  it("an invalid address does not throw offline", () => withEnv({ KEYCONNECT_BASE_URL: "http://kc.example.com" }, async () => {
    assert.deepEqual(await provider().refreshModels(offline({ stored: stored("http://kc.example.com") })), []);
  }));
  it("a persisted model's recommended API fills the dialect map", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com" }, async () => {
    await provider().refreshModels(offline({ stored: stored("https://kc.example.com") }));
    const { dialectOf } = await import("../../../pi-provider/src/models.ts");
    assert.equal(dialectOf("https://kc.example.com", "anthropic/old", undefined), "chat_completions");
    assert.equal(dialectOf("https://kc2.example.com", "anthropic/old", undefined), "responses", "other server: default");
  }));
  it("the in-process list survives a reload of the extension (new factory call, same process)", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(net().ctx);
    const reloaded = provider(); // factory called again, like a package reload
    const list = await reloaded.refreshModels(offline());
    assert.equal(list.length, 4);
    process.env.KEYCONNECT_BASE_URL = "https://other.example.com";
    assert.deepEqual(await reloaded.refreshModels(offline()), [], "in-process list of another server is dropped");
  }));
  it("a persisted list wins over the in-process one", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(net().ctx);
    const list = await provider().refreshModels(offline({ stored: stored(fake.url) }));
    assert.deepEqual(list.map((m: any) => m.id), ["anthropic/old"]);
  }));
  it("the address of a sign-in credential serves the offline phase", () => withEnv({}, async () => {
    const credential = { type: "oauth", access: "k", server: fake.url };
    assert.equal((await provider().refreshModels(offline({ credential, stored: stored(fake.url) }))).length, 1);
    assert.deepEqual(await provider().refreshModels(offline({ credential, stored: stored("https://kc.example.com") })), [], "other server's list dropped");
  }));
  it("a refused-key refresh with a sign-in credential names the new sign-in", () => withEnv({}, async () => {
    fake.validKey = "something-else";
    await assert.rejects(provider().refreshModels(refreshCtx({ credential: { type: "oauth", access: "revoked", server: fake.url } }).ctx), { message: KEY_REFUSED });
  }));
});

describe("dialect map", () => {
  it("a network refresh fills it per server and model id; the model's own field is the second source", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(net().ctx);
    const { dialectOf } = await import("../../../pi-provider/src/models.ts");
    assert.equal(dialectOf(fake.url, "moonshotai/kimi-k2", undefined), "chat_completions");
    assert.equal(dialectOf(fake.url, "anthropic/claude-sonnet-4-5", "chat_completions"), "responses", "map wins over a stale field");
    assert.equal(dialectOf(fake.url, "not/listed", "chat_completions"), "chat_completions", "field is the fallback");
    assert.equal(dialectOf(fake.url, "not/listed", undefined), "responses", "default");
  }));
  it("two servers never mix", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    await provider().refreshModels(net().ctx);
    const { dialectOf } = await import("../../../pi-provider/src/models.ts");
    assert.equal(dialectOf("https://other.example.com", "moonshotai/kimi-k2", undefined), "responses");
  }));
});
