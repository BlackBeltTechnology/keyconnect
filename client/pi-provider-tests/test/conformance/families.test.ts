// Conformance leg (task 6.1, protocol-conformance "The pi package is part of the conformance suite"): the package on
// its pinned pi, against the docker test stack. Needs the stack up: eval "$(ops/test-stack.sh env N)";
// ops/test-stack.sh N up --build; KC_STACK_UP=1 npm run conformance --prefix client/pi-provider-tests
//
// Per family: a two-turn tool conversation over responses (the default); the Claude thinking + tool conversation with
// three signed thinking blocks replayed byte-identical; and, with the chat completions families file listing the one
// family (written into the api container and restored, as tests/e2e/conformance-families.spec.ts does), each family
// over chat completions with reasoning.
import { after, before, describe, it } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import factory from "../../../pi-provider/src/index.ts";
import { startWorld, type World } from "../helpers/world.ts";
import { STATE_KEY } from "../helpers/env.ts";

const FAMILIES: Record<string, string> = { claude: "Claude", openai: "OpenAI", gemini: "Gemini", deepseek: "DeepSeek", kimi: "Kimi", glm: "GLM" };
const TOOLS = [{ name: "lookup", description: "Look a thing up.", parameters: { type: "object", properties: {} } }];
const USAGE = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } };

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

/** A fresh pi ModelRuntime with the package registered, signed in through "KeyConnect" (server and key stored as one credential), models refreshed. */
async function pi(key: string) {
  const dir = mkdtempSync(join(tmpdir(), "kc-conf-"));
  dirs.push(dir);
  delete process.env.KEYCONNECT_BASE_URL; // the sign-in carries the address
  delete process.env.KEYCONNECT_API_KEY;
  delete (globalThis as any)[STATE_KEY];
  const rt = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: join(dir, "models.json"), refreshOnCreate: false });
  (factory as any)({ registerProvider: (n: string, c: any) => rt.registerProvider(n, c) });
  const answers = [proxy, key];
  // "KeyConnect", "Paste an API key": checks the key on /v1/models
  await rt.login("keyconnect", "oauth", { prompt: async (q: any) => (q.type === "select" ? "key" : answers.shift()), notify: () => {} } as any);
  await new Promise((r) => setTimeout(r, 150)); // let the background offline refreshes settle
  const refreshed = await rt.refresh({ allowNetwork: true });
  assert.equal(refreshed.errors.size, 0, String(refreshed.errors.get("keyconnect")?.message));
  return rt;
}

async function run(rt: ModelRuntime, model: any, context: any, options: Record<string, unknown> = {}) {
  let payload: any;
  const stream = rt.streamSimple(model, context, { onPayload: (p: any) => { payload = p; return undefined; }, ...options } as any);
  for await (const _ of stream) { /* drain */ }
  return { message: await stream.result(), payload };
}

const toolResult = (call: any) => ({ role: "toolResult", toolCallId: call.id, toolName: call.name, content: [{ type: "text", text: "r1" }], isError: false, timestamp: 2 });
const calls = (m: any) => m.content.filter((c: any) => c.type === "toolCall");
const texts = (m: any) => m.content.filter((c: any) => c.type === "text" && c.text);

describe("every family over responses (the default)", () => {
  for (const name of Object.keys(FAMILIES)) {
    it(`${name}: two-turn tool conversation through the package`, async () => {
      const fam = await world.call("family", { name });
      const rt = await pi(fam.key);
      const model = rt.getModel("keyconnect", fam.model)!;
      assert.ok(model, `${fam.model} is listed for the key`);
      assert.equal(model.api, "keyconnect");
      assert.equal((model as any).recommendedApi, "responses");
      const context: any = { systemPrompt: "Be brief.", messages: [{ role: "user", content: "Look it up.", timestamp: 0 }], tools: TOOLS };
      const one = await run(rt, model, context);
      assert.notEqual(one.message.stopReason, "error", String(one.message.errorMessage));
      assert.ok(Array.isArray(one.payload?.input), "sent as an OpenAI Responses request");
      let assistant: any = one.message;
      if (name !== "gemini") assert.equal(one.message.stopReason, "toolUse");
      else assistant = { role: "assistant", content: [{ type: "toolCall", id: "call_1|fc_1", name: "lookup", arguments: {} }], api: "keyconnect", provider: "keyconnect", model: model.id, usage: USAGE, stopReason: "toolUse", timestamp: 1 };
      const [call] = calls(assistant);
      assert.ok(call, "a tool call to answer");
      await world.call("second", { name, upstream: fam.upstream });
      context.messages.push(assistant, toolResult(call));
      const two = await run(rt, model, context);
      assert.equal(two.message.stopReason, "stop", String(two.message.errorMessage));
      assert.ok(texts(two.message).length > 0);
      const last = (await world.call("requests", { last: 1 })).requests.at(-1);
      assert.ok(JSON.stringify(last.body).includes("r1"), "the tool result reached the provider");
    });
  }
});

describe("Claude thinking and tools", () => {
  it("three signed thinking blocks come back to Claude byte-identical, in order, across turns", async () => {
    const fam = await world.call("claude_signatures");
    const rt = await pi(fam.key);
    const model = rt.getModel("keyconnect", fam.model)!;
    assert.ok(model);
    const context: any = { messages: [{ role: "user", content: "q1", timestamp: 0 }], tools: TOOLS };
    const one = await run(rt, model, context, { reasoning: "low" });
    assert.equal(one.message.stopReason, "toolUse", String(one.message.errorMessage));
    assert.ok(one.message.content.some((c: any) => c.type === "thinking" && c.thinkingSignature), "a signed thinking block (LiteLLM carries all three signatures in one reasoning item)");
    const [call] = calls(one.message);
    await world.call("claude_text", { upstream: fam.upstream });
    context.messages.push(one.message, toolResult({ ...call }));
    const two = await run(rt, model, context, { reasoning: "low" });
    assert.equal(two.message.stopReason, "stop", String(two.message.errorMessage));
    const sent = (await world.call("sent_thinking")).blocks;
    assert.deepEqual(sent.map((b: any) => b.signature), fam.signatures, "signatures byte-identical, in order");
    assert.deepEqual(sent.map((b: any) => b.type), ["thinking", "thinking", "thinking"]);
  });
});

describe("a family listed for chat completions", () => {
  for (const [name, display] of Object.entries(FAMILIES)) {
    it(`${name}: listed as "${display}", answered over /v1/chat/completions with reasoning`, async () => {
      await world.call("families_file", { names: [display] });
      try {
        const fam = await world.call("family", { name, dialect: "chat", prefix: true });
        const rt = await pi(fam.key);
        const model: any = rt.getModel("keyconnect", fam.model);
        assert.ok(model, `${fam.model} is listed`);
        assert.equal(model.recommendedApi, "chat_completions");
        assert.equal(model.family, name);
        assert.ok(model.compat?.thinkingFormat, "the family's compat is set");
        const context: any = { messages: [{ role: "user", content: "Look it up.", timestamp: 0 }], tools: TOOLS };
        const one = await run(rt, model, context, { reasoning: "low" });
        assert.notEqual(one.message.stopReason, "error", String(one.message.errorMessage));
        assert.ok(Array.isArray(one.payload?.messages), "sent as a chat completions request");
        let assistant: any = one.message;
        if (name !== "gemini") assert.equal(one.message.stopReason, "toolUse");
        else assistant = { role: "assistant", content: [{ type: "toolCall", id: "call_1", name: "lookup", arguments: {} }], api: "keyconnect", provider: "keyconnect", model: model.id, usage: USAGE, stopReason: "toolUse", timestamp: 1 };
        if (name !== "gemini") {
          assert.ok(one.message.content.some((c: any) => c.type === "thinking" && c.thinking), "reasoning came back");
        }
        const [call] = calls(assistant);
        await world.call("second", { name, upstream: fam.upstream, dialect: "chat" });
        context.messages.push(assistant, toolResult(call));
        const two = await run(rt, model, context, { reasoning: "low" });
        assert.equal(two.message.stopReason, "stop", String(two.message.errorMessage));
        assert.ok(texts(two.message).length > 0);
      } finally {
        await world.call("restore_families");
      }
    });
  }
});
