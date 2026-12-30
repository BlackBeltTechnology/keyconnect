// oauth.login (design D3): spec "Sign in with /login keyconnect", "Server address sources". Against the local fake.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { withEnv } from "../helpers/env.ts";
import { provider, wireModels } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { LOGIN_REFUSED, NO_SERVER, noServerAt } from "../../../pi-provider/src/settings.ts";

let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); fake.validKey = "kc-good"; });
afterEach(async () => { await fake.close(); });

type Prompt = { message: string; placeholder?: string; allowEmpty?: boolean; type?: string };
/** Callbacks answering the prompts in order; records prompts and progress. */
function callbacks(answers: string[], signal?: AbortSignal) {
  const prompts: Prompt[] = [];
  const progress: string[] = [];
  const queue = [...answers];
  return {
    prompts, progress,
    cb: {
      onPrompt: async (p: Prompt) => { prompts.push(p); return queue.shift() ?? ""; },
      onSelect: async () => "key", // the paste way (the browser way: device-login.test.ts)
      onProgress: (m: string) => { progress.push(m); },
      signal,
    },
  };
}
const login = (cb: any) => provider().oauth.login(cb);
const loginRequests = () => fake.requests.filter((r) => r.path === "/v1/models");

describe("sign in", () => {
  it("with KEYCONNECT_BASE_URL the server prompt shows that address and takes an empty answer", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = `${fake.url}/v1`;
    const { cb, prompts } = callbacks(["", "kc-good"]);
    await login(cb);
    assert.equal(prompts[0].message, `KeyConnect server address (leave empty for ${fake.url})`);
    assert.equal(prompts[0].placeholder, fake.url);
    assert.equal(prompts[0].allowEmpty, true);
  }));

  it("asks for the server, then the key as a secret; returns the credential", () => withEnv({}, async () => {
    const { cb, prompts, progress } = callbacks([fake.url, "kc-good"]);
    const before = Date.now();
    const cred = await login(cb);
    assert.equal(prompts.length, 2);
    assert.equal(prompts[0].message, "KeyConnect server address");
    assert.equal(prompts[0].placeholder, "https://keyconnect.example.com");
    assert.equal(prompts[0].allowEmpty, false);
    assert.equal(prompts[1].allowEmpty, undefined);
    assert.equal(prompts[1].type, "secret", "masked where the host masks secrets");
    assert.deepEqual(progress, [`Signed in to KeyConnect at ${fake.url}`]);
    assert.deepEqual({ ...cred, expires: 0 }, { access: "kc-good", refresh: "", expires: 0, server: fake.url });
    assert.ok(cred.expires >= before + 99 * 365 * 24 * 3600 * 1000);
    assert.equal(loginRequests().length, 1);
    assert.equal(loginRequests()[0].headers.authorization, "Bearer kc-good");
  }));

  it("an empty server answer takes KEYCONNECT_BASE_URL", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    const cred = await login(callbacks(["", "kc-good"]).cb);
    assert.equal(cred.server, fake.url);
  }));

  it("an empty answer without the variable fails with the no-server text and asks for no key", () => withEnv({}, async () => {
    const { cb, prompts } = callbacks(["", "kc-good"]);
    await assert.rejects(login(cb), { message: NO_SERVER });
    assert.equal(prompts.length, 1);
    assert.equal(fake.requests.length, 0);
  }));

  it("normalises the address: a copied /v1 or trailing / is stripped", () => withEnv({}, async () => {
    assert.equal((await login(callbacks([`${fake.url}/v1`, "kc-good"]).cb)).server, fake.url);
    assert.equal((await login(callbacks([`${fake.url}/`, "kc-good"]).cb)).server, fake.url);
  }));

  it("refuses plain http to another host and any other path, fetching nothing", () => withEnv({}, async () => {
    await assert.rejects(login(callbacks(["http://kc.example.com", "kc-good"]).cb), /https/);
    await assert.rejects(login(callbacks([`${fake.url}/api`, "kc-good"]).cb), /KeyConnect/);
    assert.equal(fake.requests.length, 0);
  }));

  it("a refused key (HTTP 401) ends with the refused-key text and no progress", () => withEnv({}, async () => {
    const { cb, progress } = callbacks([fake.url, "kc-bad"]);
    await assert.rejects(login(cb), { message: "KeyConnect refused the key. Create a new key on the API access page." });
    assert.equal(LOGIN_REFUSED, "KeyConnect refused the key. Create a new key on the API access page.");
    assert.deepEqual(progress, []);
  }));

  it("an unreachable address ends with 'No KeyConnect server at <address>'", () => withEnv({}, async () => {
    const dead = await startFake();
    const url = dead.url;
    await dead.close();
    await assert.rejects(login(callbacks([url, "kc-good"]).cb), { message: noServerAt(url) });
    assert.equal(noServerAt(url), `No KeyConnect server at ${url}`);
  }));

  it("an address that does not answer /v1/models as KeyConnect (404, 503, other shape) ends with the same text", () => withEnv({}, async () => {
    fake.modelsStatus = 503;
    await assert.rejects(login(callbacks([fake.url, "kc-good"]).cb), { message: noServerAt(fake.url) });
    fake.modelsStatus = 200;
    fake.models = { nothing: true };
    await assert.rejects(login(callbacks([fake.url, "kc-good"]).cb), { message: noServerAt(fake.url) });
    fake.models = "not json at all";
    await assert.rejects(login(callbacks([fake.url, "kc-good"]).cb), { message: noServerAt(fake.url) });
  }));

  it("an empty key is refused without a request", () => withEnv({}, async () => {
    await assert.rejects(login(callbacks([fake.url, "  "]).cb), { message: LOGIN_REFUSED });
    assert.equal(fake.requests.length, 0);
  }));

  it("a cancelled prompt (the host rejects) ends the sign-in and fetches nothing", () => withEnv({}, async () => {
    await assert.rejects(login({ onPrompt: async () => { throw new Error("cancelled"); }, onProgress() {} }), { message: "cancelled" });
    assert.equal(fake.requests.length, 0);
  }));

  it("an aborted signal after the prompts fetches nothing and returns no credential", () => withEnv({}, async () => {
    const ac = new AbortController();
    const { cb } = callbacks([fake.url, "kc-good"], ac.signal);
    const prompt = cb.onPrompt;
    cb.onPrompt = async (p) => { const v = await prompt(p); if (p.allowEmpty === undefined) ac.abort(); return v; };
    await assert.rejects(login(cb));
    assert.equal(fake.requests.length, 0);
  }));

  it("an abort during the key check ends the sign-in", () => withEnv({}, async () => {
    const ac = new AbortController();
    const slow = await startFake();
    slow.validKey = "kc-good";
    try {
      const done = login(callbacks([slow.url, "kc-good"], ac.signal).cb);
      ac.abort();
      await assert.rejects(done);
    } finally { await slow.close(); }
  }));

  it("sign-in output carries no key: the error and progress texts never contain it", () => withEnv({}, async () => {
    const { cb, progress } = callbacks([fake.url, "kc-refused-key"]);
    await assert.rejects(login(cb), (e: Error) => !e.message.includes("kc-refused-key"));
    const ok = callbacks([fake.url, "kc-good"]);
    await login(ok.cb);
    assert.ok(![...progress, ...ok.progress].some((m) => m.includes("kc-good") || m.includes("kc-refused")));
  }));
});

describe("credential to key string", () => {
  it("getApiKey returns <server>|<key>; refreshToken returns the credential itself", async () => {
    const o = provider().oauth;
    const cred = { access: "kc-good", refresh: "", expires: 1, server: "https://kc.example.com" };
    assert.equal(o.getApiKey(cred), "https://kc.example.com|kc-good");
    assert.equal(await o.refreshToken(cred), cred);
  });
});
