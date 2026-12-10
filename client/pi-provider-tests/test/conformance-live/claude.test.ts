// Live conformance (protocol-conformance "The pi package is part of the conformance suite", live Claude leg): the
// package on its pinned pi through the stack to a dedicated Claude Max account (OAuth token in KC_LIVE_CLAUDE_OAT).
// Three turns of thinking plus tools, turn 3 with two parallel tool calls. Checks that Claude accepts every turn and
// that each signature pi received is sent back byte-identical (the replayed reasoning items equal the received ones).
// Skips unless KC_CONFORMANCE_LIVE=1; fails when it is set but the secret is missing (as live_secret in
// tests/conformance/conftest.py). Run: KC_STACK_UP=1 KC_CONFORMANCE_LIVE=1 npm run conformance:live
import { after, before, describe, it } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import factory from "../../../pi-provider/src/index.ts";
import { startWorld, type World } from "../helpers/world.ts";
import { STATE_KEY } from "../helpers/env.ts";

const LIVE = process.env.KC_CONFORMANCE_LIVE === "1";
const TOOLS = ["get_weather", "get_population"].map((name) => ({
  name,
  description: `Return the ${name.split("_")[1]} of a city.`,
  parameters: { type: "object", properties: { city: { type: "string" } }, required: ["city"] },
}));
const PROMPTS = [
  "Use get_weather for Paris.",
  "Now use get_population for Paris.",
  "Call get_weather and get_population for Berlin in parallel, in one turn.",
];

let world: World | undefined;
let dir: string | undefined;

before(async () => {
  if (!LIVE) return;
  assert.ok(process.env.KC_LIVE_CLAUDE_OAT, "KC_LIVE_CLAUDE_OAT is not set in the conformance-live environment");
  assert.equal(process.env.KC_STACK_UP, "1", "no stack: start one and set KC_STACK_UP=1");
  world = startWorld();
});
after(async () => {
  await world?.close();
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const toolResult = (c: any) => ({
  role: "toolResult", toolCallId: c.id, toolName: c.name, isError: false, timestamp: 0,
  content: [{ type: "text", text: `${c.name}(${c.arguments?.city}) = 42` }],
});

describe("live Claude through the package", { skip: LIVE ? false : "live conformance only (KC_CONFORMANCE_LIVE=1)" }, () => {
  it("three turns of thinking and tools: every turn accepted, signatures byte-identical", async () => {
    const fam = await world!.call("claude_live");
    const proxy = (await world!.call("info")).proxy;
    dir = mkdtempSync(join(tmpdir(), "kc-live-"));
    delete process.env.KEYCONNECT_BASE_URL; // the sign-in carries the address
    delete process.env.KEYCONNECT_API_KEY;
    delete (globalThis as any)[STATE_KEY];
    const rt = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: join(dir, "models.json"), refreshOnCreate: false });
    (factory as any)({ registerProvider: (n: string, c: any) => rt.registerProvider(n, c) });
    const answers = [proxy, fam.key];
    await rt.login("keyconnect", "oauth", { prompt: async () => answers.shift(), notify: () => {} } as any);
    await new Promise((r) => setTimeout(r, 150));
    const refreshed = await rt.refresh({ allowNetwork: true });
    assert.equal(refreshed.errors.size, 0, String(refreshed.errors.get("keyconnect")?.message));
    const model = rt.getModel("keyconnect", fam.model)!;
    assert.ok(model, "the live account's model is listed");

    const messages: any[] = [];
    let received: string[] = []; // encrypted_content of every reasoning item pi received so far, in order
    let sawThinking = false;
    for (const [i, prompt] of PROMPTS.entries()) {
      const turn = i + 1;
      messages.push({ role: "user", content: prompt, timestamp: 0 });
      for (let step = 0; step < 8; step++) {
        let payload: any;
        const stream = rt.streamSimple(model, { messages, tools: TOOLS } as any, {
          reasoning: "low", sessionId: `live-${fam.tag}`,
          onPayload: (p: any) => { payload = p; return undefined; },
        } as any);
        for await (const _ of stream) { /* drain */ }
        const m: any = await stream.result();
        assert.notEqual(m.stopReason, "error", `turn ${turn}: Claude refused (risk register): ${m.errorMessage}`);
        const sent = (payload?.input ?? []).filter((x: any) => x.type === "reasoning").map((x: any) => x.encrypted_content);
        assert.deepEqual(sent, received, `turn ${turn}: signatures sent back byte-identical and in order`);
        for (const b of m.content) {
          if (b.type !== "thinking") continue;
          sawThinking = true;
          const item = b.thinkingSignature ? JSON.parse(b.thinkingSignature) : undefined;
          if (item?.encrypted_content) received.push(item.encrypted_content);
        }
        messages.push(m);
        const calls = m.content.filter((c: any) => c.type === "toolCall");
        if (turn === 3 && calls.length) assert.equal(calls.length, 2, `turn 3 wanted 2 parallel tool calls, got ${calls.length}`);
        if (!calls.length) break;
        messages.push(...calls.map(toolResult));
      }
    }
    assert.ok(sawThinking, "Claude returned thinking");
    assert.ok(received.length > 0, "at least one signature was received and replayed");
  });
});
