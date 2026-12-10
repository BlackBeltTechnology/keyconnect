// Task 4.1 install check with the pinned pi binary: `pi install ./client/pi-provider` into a clean agent directory,
// the provider is listed, a real print-mode request resolves @earendil-works/pi-ai/compat and reaches the fake,
// and the package directory still has no node_modules.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { existsSync, mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { wireModels } from "../helpers/provider.ts";
import factory from "../../../pi-provider/src/index.ts";

const PI = resolve(import.meta.dirname, "../../node_modules/.bin/pi");
const PKG = resolve(import.meta.dirname, "../../../pi-provider");
let fake: Fake;
let dir: string;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); dir = mkdtempSync(join(tmpdir(), "kc-install-")); });
afterEach(async () => { await fake.close(); rmSync(dir, { recursive: true, force: true }); });

// async: the fake server lives in this process, a blocking call would starve it
const run = promisify(execFile);
const pi = async (args: string[], extra: Record<string, string> = {}): Promise<string> => {
  const call = run(PI, args, {
    cwd: dir,
    encoding: "utf8",
    env: { ...process.env, PI_CODING_AGENT_DIR: dir, PI_OFFLINE: "", KEYCONNECT_BASE_URL: fake.url, KEYCONNECT_API_KEY: "kc-install-key", ...extra },
    timeout: 60_000,
  });
  call.child.stdin?.end(); // print mode reads a piped stdin until it closes
  return (await call).stdout;
};

describe("pi install ./client/pi-provider with the pinned pi", () => {
  it("installs, lists keyconnect and serves a request over both dialects", async () => {
    await pi(["install", PKG]);
    assert.ok(readFileSync(join(dir, "settings.json"), "utf8").includes("pi-provider"));
    // what an interactive pi start does in the background: a network refresh that persists the list
    const rt = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: join(dir, "models.json"), refreshOnCreate: false });
    (factory as any)({ registerProvider: (n: string, c: any) => rt.registerProvider(n, c) });
    process.env.KEYCONNECT_BASE_URL = fake.url;
    process.env.KEYCONNECT_API_KEY = "kc-install-key";
    const r = await rt.refresh({ allowNetwork: true });
    assert.equal(r.errors.size, 0, String(r.errors.get("keyconnect")?.message));
    delete process.env.KEYCONNECT_BASE_URL;
    delete process.env.KEYCONNECT_API_KEY;

    const listing = await pi(["--list-models", "keyconnect"]);
    assert.match(listing, /keyconnect\s+anthropic\/claude-sonnet-4-5/);
    assert.match(listing, /keyconnect\s+moonshotai\/kimi-k2/);

    assert.match(await pi(["-p", "--no-session", "--model", "keyconnect/anthropic/claude-sonnet-4-5", "say hi"]), /ok/);
    assert.match(await pi(["-p", "--no-session", "--model", "keyconnect/moonshotai/kimi-k2", "say hi"]), /ok/);
    const posts = fake.requests.filter((q) => q.method === "POST").map((q) => q.path);
    assert.ok(posts.includes("/v1/responses") && posts.includes("/v1/chat/completions"), posts.join());
    assert.ok(fake.requests.filter((q) => q.method === "POST").every((q) => q.headers.authorization === "Bearer kc-install-key"));
    assert.ok(!existsSync(join(PKG, "node_modules")), "the package directory has no node_modules");
  });
});
