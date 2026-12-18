// Stack leg of the browser sign-in (group-admins-and-admin-plugin 9.7): pi's ModelRuntime runs "KeyConnect" with only
// the host steps the pi-agent-dashboard renders (text, select, device_code, progress); the person approves the shown
// code in the web client (world.py `approve_device`); pi stores the new key "pi on <this computer>" with the address
// and lists the models. A denied code stores nothing.
import { after, before, describe, it } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { hostname, tmpdir } from "node:os";
import { join } from "node:path";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import factory from "../../../pi-provider/src/index.ts";
import { STATE_KEY } from "../helpers/env.ts";
import { startWorld, type World } from "../helpers/world.ts";

let world: World;
let proxy: string;
const dirs: string[] = [];

before(async () => {
  assert.equal(process.env.KC_STACK_UP, "1", 'no stack: eval "$(ops/test-stack.sh env N)"; ops/test-stack.sh N up --build; then KC_STACK_UP=1 npm run conformance');
  world = startWorld();
  proxy = (await world.call("info")).proxy;
});
after(async () => {
  await world?.close();
  for (const d of dirs) rmSync(d, { recursive: true, force: true });
});

async function runtime() {
  const dir = mkdtempSync(join(tmpdir(), "kc-device-"));
  dirs.push(dir);
  delete process.env.KEYCONNECT_BASE_URL;
  delete process.env.KEYCONNECT_API_KEY;
  delete (globalThis as any)[STATE_KEY];
  const rt = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: join(dir, "models.json"), refreshOnCreate: false });
  (factory as any)({ registerProvider: (n: string, c: any) => rt.registerProvider(n, c) });
  return { rt, dir };
}

/** The dashboard's view of the sign-in: every step it would render, in order; the device code answered by `person`. */
function host(person: (userCode: string) => Promise<unknown>) {
  const steps: any[] = [];
  let answered: Promise<unknown> = Promise.resolve();
  return {
    steps,
    done: () => answered,
    callbacks: {
      prompt: async (q: any) => { steps.push({ type: q.type, message: q.message, options: q.options }); return q.type === "select" ? q.options[0].id : proxy; },
      notify: (n: any) => { steps.push(n); if (n.type === "device_code") answered = person(n.userCode); },
    } as any,
  };
}

describe("browser sign-in on the stack", () => {
  it("select -> device_code -> approved in the web client -> one stored credential with the new named key", async () => {
    const { rt, dir } = await runtime();
    let approved: any;
    const h = host(async (code) => { approved = await world.call("approve_device", { user_code: code }); });
    const credential = await rt.login("keyconnect", "oauth", h.callbacks);
    await h.done();
    const device = hostname().split(".")[0];
    assert.deepEqual(h.steps.map((s) => s.type), ["text", "select", "device_code", "progress"]);
    assert.equal(h.steps[1].options[0].label, "Sign in with the browser");
    assert.equal(h.steps[2].verificationUri, `${proxy}/device`);
    assert.equal(h.steps[3].message, `Signed in to KeyConnect at ${proxy}`);
    assert.equal(approved.name, `pi on ${device}`);
    const { keys } = await world.call("device_keys");
    assert.ok(keys.includes(`pi on ${device}`), `listed on the API access page: ${keys}`);
    const stored = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect;
    assert.equal(stored.type, "oauth");
    assert.equal(stored.server, proxy);
    assert.equal(stored.access, credential.access);
    assert.ok(stored.access.startsWith("sk-"));
    await new Promise((r) => setTimeout(r, 150));
    const refreshed = await rt.refresh({ allowNetwork: true });
    assert.equal(refreshed.errors.size, 0, String(refreshed.errors.get("keyconnect")?.message));
  });

  it("a denied sign-in ends with the not-approved text and stores nothing", async () => {
    const { rt, dir } = await runtime();
    const h = host((code) => world.call("approve_device", { user_code: code, deny: true }));
    const outcome = await rt.login("keyconnect", "oauth", h.callbacks).then(() => "signed in", (e: Error) => e.message);
    assert.equal((await h.done() as any).answer, "deny");
    assert.equal(outcome, "KeyConnect sign-in was not approved.");
    let stored: unknown;
    try { stored = JSON.parse(readFileSync(join(dir, "auth.json"), "utf8")).keyconnect; } catch { stored = undefined; }
    assert.equal(stored, undefined);
  });
});
