// Error labelling: spec "KeyConnect refusals are labelled, not reworded". Design D2; spike 1.2 point 5.
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { isContextOverflow, isRetryableAssistantError, openAICompletionsApi, openAIResponsesApi } from "@earendil-works/pi-ai/compat";
import { withEnv } from "../helpers/env.ts";
import { drain, listed, provider, terminals, userContext, wireModels, USAGE_ZERO } from "../helpers/provider.ts";
import { startFake, type Fake } from "../helpers/fake-server.ts";
import { createStreamSimple } from "../../../pi-provider/src/stream.ts";

let fake: Fake;
beforeEach(async () => { fake = await startFake({ models: JSON.parse(wireModels) }); });
afterEach(async () => { await fake.close(); });

const NO_ROOM = { error: { message: "No room: every account in your group is at its limit", type: "keyconnect_no_room", code: "keyconnect_no_room" } };
const SUFFIX = " (KeyConnect)";
const ids = ["anthropic/claude-sonnet-4-5", "moonshotai/kimi-k2"];
const asMessage = (text: string) => ({ role: "assistant", content: [], api: "keyconnect", provider: "keyconnect", model: "x", usage: USAGE_ZERO, stopReason: "error", errorMessage: text, timestamp: 1 }) as any;

describe("gateway refusals", () => {
  for (const id of ids) {
    it(`${id}: 429 keyconnect_no_room keeps the built-in message and appends the label`, () => withEnv({}, async () => {
      const m = await listed(fake.url);
      // what the built-in client says for the same answer, called directly
      fake.script = [{ status: 429, headers: { "x-keyconnect-origin": "gateway" }, body: NO_ROOM }];
      const client = id.startsWith("moonshotai") ? openAICompletionsApi() : openAIResponsesApi();
      const direct = await client.streamSimple({ ...m[id], api: id.startsWith("moonshotai") ? "openai-completions" : "openai-responses" }, userContext(), { apiKey: "kc-stored", maxRetries: 0 } as any).result();
      fake.script = [{ status: 429, headers: { "x-keyconnect-origin": "gateway" }, body: NO_ROOM }];
      const { events, result } = await drain(provider().streamSimple(m[id], userContext(), { apiKey: "kc-stored", maxRetries: 0 }));
      assert.equal(result.stopReason, "error");
      assert.equal(terminals(events).length, 1);
      assert.ok(result.errorMessage.endsWith(SUFFIX));
      assert.equal(result.errorMessage.slice(0, -SUFFIX.length).replace(/^\S+ API error/, "API error"), direct.errorMessage.replace(/^\S+ API error/, "API error"));
      assert.match(result.errorMessage, /keyconnect_no_room/);
    }));

    it(`${id}: pi's retry and overflow decision is the same with and without the label`, () => withEnv({}, async () => {
      const m = await listed(fake.url);
      fake.script = [{ status: 429, headers: { "x-keyconnect-origin": "gateway" }, body: NO_ROOM }];
      const { result } = await drain(provider().streamSimple(m[id], userContext(), { apiKey: "kc-stored", maxRetries: 0 }));
      const plain = result.errorMessage.slice(0, -SUFFIX.length);
      for (const [a, b] of [[result.errorMessage, plain]]) {
        assert.equal(isRetryableAssistantError(asMessage(a)), isRetryableAssistantError(asMessage(b)));
        assert.equal(isContextOverflow(asMessage(a), 200000), isContextOverflow(asMessage(b), 200000));
      }
      assert.equal(isRetryableAssistantError(asMessage(result.errorMessage)), true, "a gateway 429 is retried as before");
    }));
  }

  it("the same equality for other messages pi classifies (429, 500, 503, overflow, 401, quota)", () => {
    for (const text of ["429 rate limit exceeded", "500 Internal Server Error", "503 service unavailable (overloaded)",
      "400 context_length_exceeded: maximum context length is 200000 tokens", "401 Incorrect API key", "429 You exceeded your current quota", "Connection error."]) {
      assert.equal(isRetryableAssistantError(asMessage(text)), isRetryableAssistantError(asMessage(text + SUFFIX)), text);
      assert.equal(isContextOverflow(asMessage(text), 200000), isContextOverflow(asMessage(text + SUFFIX), 200000), text);
    }
  });
});

describe("everything else passes through", () => {
  it("an error without the gateway header is unchanged (401)", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    fake.script = [{ status: 401, body: { error: { message: "Incorrect API key" } } }];
    const { result } = await drain(provider().streamSimple(m[ids[0]], userContext(), { apiKey: "kc-stored", maxRetries: 0 }));
    assert.equal(result.stopReason, "error");
    assert.ok(!result.errorMessage.includes("KeyConnect)"), result.errorMessage);
    assert.match(result.errorMessage, /401/);
  }));

  it("another origin value is not labelled", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    fake.script = [{ status: 429, headers: { "x-keyconnect-origin": "upstream" }, body: NO_ROOM }];
    const { result } = await drain(provider().streamSimple(m[ids[0]], userContext(), { apiKey: "kc-stored", maxRetries: 0 }));
    assert.ok(!result.errorMessage.endsWith(SUFFIX));
  }));

  it("a successful stream is unchanged", () => withEnv({}, async () => {
    const m = await listed(fake.url);
    const { result } = await drain(provider().streamSimple(m[ids[0]], userContext(), { apiKey: "kc-stored" }));
    assert.equal(result.stopReason, "stop");
    assert.equal(result.errorMessage, undefined);
  }));

  it("headers not reported by the client: the error passes through unlabelled and unchanged", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com" }, async () => {
    const inner = (_model: any, _ctx: any, options: any) => (async function* () {
      await options.onResponse?.({ status: 429 }, _model); // no headers reported
      yield { type: "error", reason: "error", error: asMessage("429 No room") };
    })();
    const stream = createStreamSimple(async () => ({ openAIResponsesApi: () => ({ streamSimple: inner }), openAICompletionsApi: () => ({ streamSimple: inner }) }) as any);
    const model = { id: "a/b", api: "keyconnect", provider: "keyconnect", baseUrl: "https://kc.example.com/v1" } as any;
    const { result } = await drain(stream(model, userContext(), { apiKey: "kc-stored" } as any));
    assert.equal(result.errorMessage, "429 No room");
  }));

  it("the label uses the last response before the terminal error (retries included)", () => withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com" }, async () => {
    const inner = (_model: any, _ctx: any, options: any) => (async function* () {
      await options.onResponse?.({ status: 429, headers: { "x-keyconnect-origin": "gateway" } }, _model);
      await options.onResponse?.({ status: 502, headers: {} }, _model); // the retry answered without the header
      yield { type: "error", reason: "error", error: asMessage("502 bad gateway") };
    })();
    const stream = createStreamSimple(async () => ({ openAIResponsesApi: () => ({ streamSimple: inner }), openAICompletionsApi: () => ({ streamSimple: inner }) }) as any);
    const model = { id: "a/b", api: "keyconnect", provider: "keyconnect", baseUrl: "https://kc.example.com/v1" } as any;
    const { result } = await drain(stream(model, userContext(), { apiKey: "kc-stored" } as any));
    assert.equal(result.errorMessage, "502 bad gateway");
  }));
});
