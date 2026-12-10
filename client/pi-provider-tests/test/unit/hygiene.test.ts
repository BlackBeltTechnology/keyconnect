// Secret hygiene: spec "The package handles no secret beyond its key". Task 4.7.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { withEnv } from "../helpers/env.ts";
import { drain, listed, provider, userContext, wireModels } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";

const SRC = resolve(import.meta.dirname, "../../../pi-provider/src");
let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); });
afterEach(async () => { await fake.close(); });

function sources(): { file: string; text: string }[] {
  return readdirSync(SRC).filter((f) => f.endsWith(".ts")).map((f) => ({ file: f, text: readFileSync(join(SRC, f), "utf8") }));
}

/** Capture everything the process prints while `fn` runs. */
async function capture<T>(fn: () => Promise<T>): Promise<{ out: string; value: T }> {
  const lines: string[] = [];
  const grab = (chunk: unknown) => { lines.push(String(chunk)); return true; };
  const o = process.stdout.write, e = process.stderr.write;
  const methods = ["log", "info", "warn", "error", "debug"] as const;
  const saved = methods.map((m) => console[m]);
  process.stdout.write = grab as any;
  process.stderr.write = grab as any;
  for (const m of methods) console[m] = (...a: unknown[]) => { lines.push(a.map(String).join(" ")); };
  try {
    const value = await fn();
    return { out: lines.join("\n"), value };
  } finally {
    process.stdout.write = o;
    process.stderr.write = e;
    methods.forEach((m, i) => { console[m] = saved[i] as any; });
  }
}

describe("no secret in output", () => {
  it("a failing request with debug logging prints status and origin, never the key or the body", () => withEnv({ KEYCONNECT_DEBUG: "1" }, async () => {
    const m = await listed(fake.url, "kc-hygiene-key-123");
    fake.script = [{ status: 429, headers: { "x-keyconnect-origin": "gateway" }, body: { error: { message: "No room", code: "keyconnect_no_room" } } }];
    const { out, value } = await capture(() =>
      drain(provider().streamSimple(m["anthropic/claude-sonnet-4-5"], userContext("body-hygiene-prompt-456"), { apiKey: "kc-hygiene-key-123", maxRetries: 0 })));
    assert.equal(value.result.stopReason, "error");
    assert.match(out, /429/, "status is logged");
    assert.match(out, /gateway/, "origin is logged");
    assert.ok(!out.includes("kc-hygiene-key-123"), "no key");
    assert.ok(!out.includes("body-hygiene-prompt-456"), "no request body");
    assert.ok(!out.includes("No room"), "no response body");
  }));

  it("the refresh error texts carry no key", () => withEnv({}, async () => {
    process.env.KEYCONNECT_BASE_URL = fake.url;
    fake.modelsStatus = 401;
    await assert.rejects(provider().refreshModels({ allowNetwork: true, credential: { type: "oauth", access: "kc-hygiene-key-123", server: fake.url }, signal: new AbortController().signal, publish: async () => true }),
      (e: Error) => !e.message.includes("kc-hygiene-key-123"));
  }));
});

describe("source", () => {
  it("opens no listener and writes no file", () => {
    for (const { file, text } of sources()) {
      assert.ok(!/\.listen\s*\(|createServer|\.bind\s*\(|node:net|node:dgram|node:http2?\b|node:https/.test(text), `${file}: listener/bind`);
      assert.ok(!/writeFile|appendFile|createWriteStream|mkdirSync|renameSync|copyFile/.test(text), `${file}: file write`);
    }
  });
  it("has no ! value and no command execution", () => {
    for (const { file, text } of sources()) {
      assert.ok(!/child_process|execSync|spawn\(|exec\(/.test(text), `${file}: command execution`);
      assert.ok(!/["'`]!\w/.test(text.replace(/\/\/.*$/gm, "").replace(/!==|!=/g, "")), `${file}: a "!..." string`);
    }
  });
  it("keeps the package directory free of node_modules", () => {
    const pkg = resolve(SRC, "..");
    assert.ok(!readdirSync(pkg).includes("node_modules"));
    assert.ok(statSync(pkg).isDirectory());
  });
});
