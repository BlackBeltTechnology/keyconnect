// `/login keyconnect` browser sign-in (group-admins-and-admin-plugin 9.7, design D23): pi-provider-package "Sign in with
// /login keyconnect" (Browser sign-in, Approval denied or expired, Cancelled sign-in, Signed in) against the local fake.
// The sign-in uses only onPrompt, onSelect, onDeviceCode, onProgress and the signal: no browser, no listener.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { hostname } from "node:os";
import { withEnv } from "../helpers/env.ts";
import { provider, wireModels } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { DEVICE_DENIED, DEVICE_EXPIRED, noServerAt } from "../../../pi-provider/src/settings.ts";

let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); fake.validKey = "kc-from-device"; });
afterEach(async () => { await fake.close(); });

type Select = { message: string; options: { id: string; label: string }[] };
function callbacks(way: string | undefined, signal?: AbortSignal) {
  const seen = { prompts: [] as unknown[], selects: [] as Select[], codes: [] as any[], progress: [] as string[], auth: [] as unknown[] };
  const answers = [fake.url, "kc-from-device"];
  const cb = {
    onPrompt: async (p: unknown) => { seen.prompts.push(p); return answers.shift() ?? ""; },
    onSelect: async (p: Select) => { seen.selects.push(p); return way; },
    onDeviceCode: (info: unknown) => { seen.codes.push(info); },
    onAuth: (info: unknown) => { seen.auth.push(info); },
    onProgress: (m: string) => { seen.progress.push(m); },
    signal,
  };
  return { cb, seen };
}
const login = (cb: any) => provider().oauth.login(cb);
const device = (name = hostname()) => name.split(".")[0] || "this computer";

describe("browser sign-in (device code)", () => {
  it("offers the browser first, shows the code and the address, polls until approved, stores the new key", () => withEnv({}, async () => {
    const { cb, seen } = callbacks("browser");
    const cred = await login(cb);
    assert.deepEqual(seen.selects[0].options, [{ id: "browser", label: "Sign in with the browser" }, { id: "key", label: "Paste an API key" }]);
    assert.equal(seen.prompts.length, 1, "only the server address is asked");
    assert.deepEqual(seen.codes, [{ userCode: "WDJB-MJHT", verificationUri: `${fake.url}/device`, intervalSeconds: 1, expiresInSeconds: 600 }]);
    assert.deepEqual(seen.auth, [], "no onAuth: the dashboard opens only https links");
    const start = fake.requests.find((r) => r.path === "/api/device/start")!;
    assert.deepEqual(start.body, { client: "pi", device: device() });
    assert.equal(fake.requests.filter((r) => r.path === "/api/device/poll").length, 2);
    assert.equal(fake.requests.filter((r) => r.path === "/v1/models").at(-1)!.headers.authorization, "Bearer kc-from-device");
    assert.deepEqual(seen.progress.at(-1), `Signed in to KeyConnect at ${fake.url}`);
    assert.deepEqual({ ...cred, expires: 0 }, { access: "kc-from-device", refresh: "", expires: 0, server: fake.url });
  }));

  it("the verification address is the server's own: another host in the answer is not shown", () => withEnv({}, async () => {
    fake.device.verificationUri = "https://phish.example.net/device";
    const { cb, seen } = callbacks("browser");
    await login(cb);
    assert.equal(seen.codes[0].verificationUri, `${fake.url}/device`);
  }));

  it("denied: 'KeyConnect sign-in was not approved.' and nothing returned", () => withEnv({}, async () => {
    fake.device.answer = "denied";
    await assert.rejects(login(callbacks("browser").cb), { message: DEVICE_DENIED });
    assert.equal(DEVICE_DENIED, "KeyConnect sign-in was not approved.");
    assert.equal(fake.requests.filter((r) => r.path === "/v1/models").length, 0);
  }));

  it("expired: 'The KeyConnect code expired. Run /login keyconnect again.'", () => withEnv({}, async () => {
    fake.device.answer = "expired";
    await assert.rejects(login(callbacks("browser").cb), { message: DEVICE_EXPIRED });
    assert.equal(DEVICE_EXPIRED, "The KeyConnect code expired. Run /login keyconnect again.");
  }));

  it("cancel while the code is shown stops polling and returns nothing", () => withEnv({}, async () => {
    fake.device.answerAfter = 1000;
    const ac = new AbortController();
    const { cb } = callbacks("browser", ac.signal);
    cb.onDeviceCode = () => { setTimeout(() => ac.abort(), 50); };
    const started = Date.now();
    await assert.rejects(login(cb));
    assert.ok(Date.now() - started < 3000, "the abort ends the wait at once");
    const polls = fake.requests.filter((r) => r.path === "/api/device/poll").length;
    await new Promise((r) => setTimeout(r, 1500));
    assert.equal(fake.requests.filter((r) => r.path === "/api/device/poll").length, polls, "no poll after the abort");
  }));

  it("a server without device sign-in ends with 'No KeyConnect server at <address>'", () => withEnv({}, async () => {
    fake.device.startStatus = 404;
    await assert.rejects(login(callbacks("browser").cb), { message: noServerAt(fake.url) });
  }));

  it("a dismissed choice ends the sign-in without a request", () => withEnv({}, async () => {
    await assert.rejects(login(callbacks(undefined).cb));
    assert.equal(fake.requests.length, 0);
  }));

  it("Paste an API key asks for the key as before", () => withEnv({}, async () => {
    const { cb, seen } = callbacks("key");
    const cred = await login(cb);
    assert.equal(seen.prompts.length, 2);
    assert.equal(cred.access, "kc-from-device");
    assert.equal(fake.requests.filter((r) => r.path.startsWith("/api/device/")).length, 0);
  }));
});
