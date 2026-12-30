// Registration (design D1) and the real pi model registry: spec "Provider registered with pi's provider configuration",
// "Refreshed model is routable", key and address scenarios through pi's own credential store.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { discoverAndLoadExtensions, ModelRuntime } from "@earendil-works/pi-coding-agent";
import { withEnv } from "../helpers/env.ts";
import { drain, register, userContext, wireModels } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { KEY_REFUSED } from "../../../pi-provider/src/settings.ts";

const PKG = resolve(import.meta.dirname, "../../../pi-provider");
let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); });
afterEach(async () => { await fake.close(); });

/** `register()` with one variable set, restored after. */
function withEnvSync(patch: Record<string, string>, fn: () => void) {
  const saved = Object.fromEntries(Object.keys(patch).map((k) => [k, process.env[k]]));
  Object.assign(process.env, patch);
  try { fn(); } finally {
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  }
}

const hasBang = (v: unknown): boolean =>
  typeof v === "string" ? v.startsWith("!") : v && typeof v === "object" ? Object.values(v).some(hasBang) : false;

describe("registration config", () => {
  it("registers exactly one provider keyconnect with the provider configuration", () => {
    const calls = register();
    assert.equal(calls.length, 1);
    assert.equal(calls[0].name, "keyconnect");
    const c = calls[0].config;
    assert.equal(c.api, "keyconnect");
    assert.equal(c.name, "KeyConnect", "the name in pi and in the dashboard's provider settings");
    assert.equal(c.apiKey, undefined);
    assert.equal(typeof c.streamSimple, "function");
    assert.equal(typeof c.refreshModels, "function");
    assert.equal(c.oauth.name, "KeyConnect");
    for (const f of ["login", "refreshToken", "getApiKey"]) assert.equal(typeof c.oauth[f], "function", f);
    assert.deepEqual(Object.keys(c.oauth).sort(), ["getApiKey", "login", "name", "refreshToken"]);
    for (const k of ["models", "baseUrl", "headers", "authHeader"]) assert.equal(c[k], undefined, k);
    assert.deepEqual(Object.keys(c).sort(), ["api", "name", "oauth", "refreshModels", "streamSimple"]);
  });
  it("registers the environment key only when a KeyConnect variable is set", () => {
    for (const v of ["KEYCONNECT_API_KEY", "KEYCONNECT_BASE_URL"]) {
      withEnvSync({ [v]: "x" }, () => assert.equal(register()[0].config.apiKey, "$KEYCONNECT_API_KEY", v));
    }
  });
  it("no value starts with !", () => {
    assert.equal(hasBang({ ...register()[0].config, refreshModels: undefined, streamSimple: undefined, oauth: undefined }), false);
  });
  it("the factory does no network I/O and registers no models", async () => {
    const real = globalThis.fetch;
    let fetches = 0;
    globalThis.fetch = (async () => { fetches++; throw new Error("no network in the factory"); }) as any;
    try { register(); } finally { globalThis.fetch = real; }
    assert.equal(fetches, 0);
    assert.equal(fake.requests.length, 0);
  });
});

describe("pi's own extension loader", () => {
  it("loads the package source (no node_modules in the package) and records the provider registration", async () => {
    const agent = mkdtempSync(join(tmpdir(), "kc-load-"));
    try {
      const res = await discoverAndLoadExtensions([join(PKG, "src/index.ts")], agent, agent);
      assert.deepEqual(res.errors, []);
      const regs = (res.runtime as any).pendingProviderRegistrations;
      assert.equal(regs.length, 1);
      assert.equal(regs[0].name, "keyconnect");
      assert.equal(regs[0].config.api, "keyconnect");
    } finally { rmSync(agent, { recursive: true, force: true }); }
  });
});

/** A pi ModelRuntime like pi's own (file-backed credentials, models.json path), the package registered in it. */
async function runtime(dir: string) {
  const rt = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: join(dir, "models.json"), refreshOnCreate: false });
  const calls = register();
  rt.registerProvider(calls[0].name, calls[0].config);
  // registerProvider starts a background offline refresh; a later refresh supersedes it. Let it settle so an
  // explicit refresh in a test is not itself superseded (pi's own start does the same sequence, then waits).
  await rt.refresh({ allowNetwork: false });
  await new Promise((r) => setTimeout(r, 100));
  return rt;
}
const storeKey = (rt: any, key: string) => rt.login("keyconnect", "api_key", { prompt: async () => key, notify: () => {} } as any);
/** pi's "KeyConnect" sign-in: answers the server and key prompts; returns what the host saw. */
async function signIn(rt: any, server: string, key: string) {
  const answers = [server, key];
  const seen: { prompts: any[]; notes: any[] } = { prompts: [], notes: [] };
  const credential = await rt.login("keyconnect", "oauth", {
    prompt: async (q: any) => { seen.prompts.push(q); return q.type === "select" ? "key" : answers.shift(); },
    notify: (n: any) => seen.notes.push(n),
  } as any);
  return { credential, ...seen };
}
const MODEL_IDS = ["acme/bare-model", "anthropic/claude-sonnet-4-5", "google/gemini-2.5-pro", "moonshotai/kimi-k2"];
const STATE = Symbol.for("keyconnect.pi-provider");

describe("real pi model registry", () => {
  it("registers without models and starts with nothing stored (offline phase does not fail)", () => withEnv({}, async (dir) => {
    const rt = await runtime(dir);
    const r = await rt.refresh({ allowNetwork: false });
    assert.equal(r.errors.size, 0);
    assert.deepEqual(rt.getModels("keyconnect"), []);
    const auth = rt.getProvider("keyconnect")!.auth;
    assert.equal(auth.oauth?.name, "KeyConnect", "/login offers the KeyConnect sign-in");
    assert.equal(auth.apiKey, undefined, "no generic API key method: it would store a key without an address");
    assert.equal(rt.getProvider("keyconnect")!.name, "KeyConnect");
  }));

  it("a network refresh with nothing stored and no variable sends nothing and lists nothing", () => withEnv({}, async (dir) => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const rt = await runtime(dir);
    const r = await rt.refresh({ allowNetwork: true });
    assert.ok(r.errors.get("keyconnect"));
    assert.deepEqual(rt.getModels("keyconnect"), []);
    assert.equal(fake.requests.length, 0);
  }));

  it("sign-in: prompts, progress, one stored credential, models listed and routed with the bare key to its server", () => withEnv({}, async (dir) => {
    fake.validKey = "kc-signed-in";
    const rt = await runtime(dir);
    const { credential, prompts, notes } = await signIn(rt, fake.url, "kc-signed-in");
    assert.deepEqual(prompts.map((p) => [p.type, p.placeholder, p.allowEmpty]), [["text", "https://keyconnect.example.com", false], ["select", undefined, undefined], ["secret", undefined, undefined]]);
    assert.deepEqual(notes, [{ type: "progress", message: `Signed in to KeyConnect at ${fake.url}` }]);
    assert.equal(credential.server, fake.url);
    const stored = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect;
    assert.deepEqual({ ...stored, expires: undefined }, { type: "oauth", access: "kc-signed-in", refresh: "", server: fake.url, expires: undefined });
    assert.ok(stored.expires > Date.now() + 50 * 365 * 24 * 3600 * 1000, "never refreshed in practice");
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.size, 0, String(r.errors.get("keyconnect")?.message));
    assert.deepEqual(rt.getModels("keyconnect").map((m) => m.id).sort(), MODEL_IDS);
    const claude = rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!;
    assert.equal(claude.api, "keyconnect");
    const { result } = await drain(rt.streamSimple(claude, userContext(), {} as any));
    assert.equal(result.stopReason, "stop", String(result.errorMessage));
    const post = fake.requests.find((q) => q.method === "POST")!;
    assert.equal(post.path, "/v1/responses");
    assert.equal(post.headers.authorization, "Bearer kc-signed-in");
    await drain(rt.streamSimple(rt.getModel("keyconnect", "moonshotai/kimi-k2")!, userContext(), {} as any));
    assert.equal(fake.requests.filter((q) => q.method === "POST").at(-1)!.path, "/v1/chat/completions");
  }));

  it("browser sign-in: select -> device_code -> one stored credential, models listed (pi's host steps only)", () => withEnv({}, async (dir) => {
    fake.validKey = "kc-from-device";
    const rt = await runtime(dir);
    const seen: { prompts: any[]; notes: any[] } = { prompts: [], notes: [] };
    const credential = await rt.login("keyconnect", "oauth", {
      prompt: async (q: any) => { seen.prompts.push(q); return q.type === "select" ? q.options[0].id : fake.url; },
      notify: (n: any) => seen.notes.push(n),
    } as any);
    assert.deepEqual(seen.prompts.map((p) => p.type), ["text", "select"]);
    assert.equal(seen.prompts[1].options[0].label, "Sign in with the browser");
    assert.deepEqual(seen.notes.map((n) => n.type), ["device_code", "progress"]);
    assert.equal(seen.notes[0].userCode, "WDJB-MJHT");
    assert.equal(seen.notes[0].verificationUri, `${fake.url}/device`);
    assert.equal(credential.access, "kc-from-device");
    const stored = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect;
    assert.deepEqual({ ...stored, expires: undefined }, { type: "oauth", access: "kc-from-device", refresh: "", server: fake.url, expires: undefined });
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.size, 0, String(r.errors.get("keyconnect")?.message));
    assert.equal(rt.getModels("keyconnect").length, 4);
  }));

  it("browser sign-in denied, expired or cancelled stores nothing", () => withEnv({}, async (dir) => {
    const rt = await runtime(dir);
    const stored = () => { try { return JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect; } catch { return undefined; } };
    const host = (signal?: AbortSignal, onCode?: () => void) => ({
      prompt: async (q: any) => (q.type === "select" ? "browser" : fake.url),
      notify: (n: any) => { if (n.type === "device_code") onCode?.(); },
      signal,
    } as any);
    for (const answer of ["denied", "expired"] as const) {
      fake.device.answer = answer;
      fake.device.polls = 0;
      await assert.rejects(rt.login("keyconnect", "oauth", host()), answer === "denied" ? /not approved/ : /code expired/);
    }
    fake.device.answerAfter = 1000;
    fake.device.polls = 0;
    const ac = new AbortController();
    await assert.rejects(rt.login("keyconnect", "oauth", host(ac.signal, () => setTimeout(() => ac.abort(), 20))));
    assert.equal(stored(), undefined);
  }));

  it("the sign-in's key is resolved to <server>|<key> for streamSimple and never needs KEYCONNECT_BASE_URL", () => withEnv({ KEYCONNECT_BASE_URL: "https://never.example.com" }, async (dir) => {
    const rt = await runtime(dir);
    await signIn(rt, fake.url, "kc-signed-in");
    assert.equal(register()[0].config.oauth.getApiKey({ server: "https://kc.example.com", access: "k" }), "https://kc.example.com|k");
    await rt.refresh({ allowNetwork: true });
    assert.equal(fake.requests[0].path, "/v1/models");
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-signed-in");
    assert.equal(rt.getModels("keyconnect").length, 4);
  }));

  it("refreshToken returns the credential unchanged and pi never calls it", () => withEnv({}, async (dir) => {
    const cred = { access: "k", refresh: "", expires: 1, server: "https://kc.example.com" };
    assert.equal(await register()[0].config.oauth.refreshToken(cred), cred);
    const rt = await runtime(dir);
    await signIn(rt, fake.url, "kc-signed-in");
    const before = readFileSync(join(dir, "auth.json"), "utf8");
    await rt.refresh({ allowNetwork: true });
    await drain(rt.streamSimple(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!, userContext(), {} as any));
    assert.equal(readFileSync(join(dir, "auth.json"), "utf8"), before);
  }));

  it("a refused key stores nothing; a cancelled sign-in stores nothing", () => withEnv({}, async (dir) => {
    fake.validKey = "the-real-key";
    const rt = await runtime(dir);
    await assert.rejects(signIn(rt, fake.url, "wrong"), /KeyConnect refused the key\. Create a new key on the API access page\./);
    const ac = new AbortController();
    const cancelled = rt.login("keyconnect", "oauth", { prompt: async () => { ac.abort(); throw new Error("cancelled"); }, notify() {}, signal: ac.signal } as any);
    await assert.rejects(cancelled);
    let stored: unknown;
    try { stored = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect; } catch { stored = undefined; }
    assert.equal(stored, undefined);
  }));

  it("pi's generic API key (stored without an address) works with KEYCONNECT_BASE_URL", () => withEnv({}, async (dir) => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const rt = await runtime(dir);
    await storeKey(rt, "kc-stored");
    assert.deepEqual(JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")), { keyconnect: { type: "api_key", key: "kc-stored" } });
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.size, 0, String(r.errors.get("keyconnect")?.message));
    assert.deepEqual(rt.getModels("keyconnect").map((m) => m.id).sort(), MODEL_IDS);
    const { result } = await drain(rt.streamSimple(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!, userContext(), {} as any));
    assert.equal(result.stopReason, "stop", String(result.errorMessage));
    const post = fake.requests.find((q) => q.method === "POST")!;
    assert.equal(post.headers.authorization, "Bearer kc-stored");
  }));

  it("the environment key (pi resolves $KEYCONNECT_API_KEY) serves refresh and requests when nothing is stored", () => withEnv({ KEYCONNECT_API_KEY: "kc-env" }, async (dir) => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const rt = await runtime(dir);
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.size, 0, String(r.errors.get("keyconnect")?.message));
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-env");
    await drain(rt.streamSimple(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!, userContext(), {} as any));
    assert.equal(fake.requests.find((q) => q.method === "POST")!.headers.authorization, "Bearer kc-env");
  }));

  it("a stored sign-in wins over the environment key and its address over KEYCONNECT_BASE_URL", () => withEnv({ KEYCONNECT_API_KEY: "kc-env" }, async (dir) => {
    process.env.KEYCONNECT_BASE_URL = "https://never.example.com";
    const rt = await runtime(dir);
    await signIn(rt, fake.url, "kc-signed-in");
    await rt.refresh({ allowNetwork: true });
    assert.equal(fake.requests[0].headers.authorization, "Bearer kc-signed-in");
    await drain(rt.streamSimple(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!, userContext(), {} as any));
    assert.equal(fake.requests.find((q) => q.method === "POST")!.headers.authorization, "Bearer kc-signed-in");
  }));

  it("a new sign-in to another server replaces the list and requests go there", () => withEnv({}, async (dir) => {
    const rt = await runtime(dir);
    await signIn(rt, fake.url, "kc-one");
    await rt.refresh({ allowNetwork: true });
    const second = await startFake({ models: JSON.parse(wireModels) });
    try {
      await signIn(rt, second.url, "kc-two");
      await rt.refresh({ allowNetwork: true });
      assert.equal(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!.baseUrl, `${second.url}/v1`);
      const before = fake.requests.length;
      await drain(rt.streamSimple(rt.getModel("keyconnect", "anthropic/claude-sonnet-4-5")!, userContext(), {} as any));
      assert.equal(fake.requests.length, before);
      assert.equal(second.requests.find((q) => q.method === "POST")!.headers.authorization, "Bearer kc-two");
    } finally { await second.close(); }
  }));

  it("a refused key keeps the models already listed and reports the new-sign-in text", () => withEnv({}, async (dir) => {
    const rt = await runtime(dir);
    await signIn(rt, fake.url, "kc-signed-in");
    await rt.refresh({ allowNetwork: true });
    fake.modelsStatus = 401;
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.get("keyconnect")?.message, KEY_REFUSED);
    assert.equal(rt.getModels("keyconnect").length, 4);
  }));

  it("persists the list: a new runtime on the same files lists it offline, for the same server only", () => withEnv({}, async (dir) => {
    const first = await runtime(dir);
    await signIn(first, fake.url, "kc-signed-in");
    await first.refresh({ allowNetwork: true });
    delete (globalThis as any)[STATE]; // a new process has no in-process list
    const second = await runtime(dir);
    await second.refresh({ allowNetwork: false });
    assert.equal(second.getModels("keyconnect").length, 4);
    assert.equal(second.getModel("keyconnect", "moonshotai/kimi-k2")?.recommendedApi, "chat_completions");
    // a different server in the credential: dropped
    const auth = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8"));
    auth.keyconnect.server = "https://other.example.com";
    writeFileSync(join(dir, "auth.json"), JSON.stringify(auth));
    delete (globalThis as any)[STATE];
    const third = await runtime(dir);
    await third.refresh({ allowNetwork: false });
    assert.deepEqual(third.getModels("keyconnect"), []);
  }));

  it("a request after a restart (models only from the persisted list) uses the persisted recommended API", () => withEnv({}, async (dir) => {
    const first = await runtime(dir);
    await signIn(first, fake.url, "kc-signed-in");
    await first.refresh({ allowNetwork: true });
    delete (globalThis as any)[STATE];
    const second = await runtime(dir);
    await second.refresh({ allowNetwork: false });
    await drain(second.streamSimple(second.getModel("keyconnect", "moonshotai/kimi-k2")!, userContext(), {} as any));
    assert.equal(fake.requests.filter((q) => q.method === "POST").at(-1)!.path, "/v1/chat/completions");
  }));
});
