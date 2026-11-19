// Runs many faux round-trip cases through pi's own client (pi-ai) in one process.
// stdin: {"fake": "<fake provider control URL>", "out": "<results file>", "timeoutMs": n, "cases": [case, ...]}
// case: {"id", "api", "baseUrl", "apiKey", "modelId", "reasoning", "options", "mode": "stream" | "nonstream",
//        "context": {...}, "turns": [{"rules": [{model, ...fake rule}], "then": {"toolResults": [...]} | {"user": t}}]}
// Per turn: the fake's rules are reset and set, pi-ai `complete()` runs (mode "nonstream": pi's own request body is
// sent with `stream: false` instead and the raw answer recorded; pi gets an error), then the fake's request log and
// every request/response between pi and KeyConnect (fetch tee) are recorded. Appends one JSON line per case to `out`:
// {"id", "turns": [{"message", "upstream", "client": [{"url", "body", "status", "text"}], "error"?}]}
import { appendFileSync } from "node:fs";
import { complete } from "@earendil-works/pi-ai/compat";

const input = JSON.parse(await new Promise((resolve) => {
  let data = "";
  process.stdin.on("data", (c) => (data += c)).on("end", () => resolve(data));
}));
const FAKE = input.fake;
const TIMEOUT = input.timeoutMs ?? 30000;

const realFetch = globalThis.fetch;
let tap = null; // {base, mode, log: [], pending: []}

globalThis.fetch = async (url, init = {}) => {
  const href = typeof url === "string" ? url : url.url ?? String(url);
  if (!tap || !href.startsWith(tap.base)) return realFetch(url, init);
  const body = typeof init.body === "string" ? init.body : null;
  const entry = { url: href, body: body === null ? null : JSON.parse(body) };
  tap.log.push(entry);
  if (tap.mode === "nonstream" && entry.body) {
    const plain = { ...entry.body, stream: false };
    delete plain.stream_options;
    entry.sent = plain;
    const headers = new Headers(init.headers);
    headers.set("content-length", String(Buffer.byteLength(JSON.stringify(plain))));
    const r = await realFetch(url, { ...init, headers, body: JSON.stringify(plain) });
    entry.status = r.status;
    entry.text = await r.text();
    return new Response(JSON.stringify({ error: { message: "faux harness: non-streamed answer recorded" } }), {
      status: 599,
      headers: { "content-type": "application/json" },
    });
  }
  const r = await realFetch(url, init);
  entry.status = r.status;
  tap.pending.push(r.clone().text().then((t) => (entry.text = t), (e) => (entry.text = `<<read error: ${e}>>`)));
  return r;
};

async function fake(path, body) {
  const r = await realFetch(`${FAKE}${path}`, body === undefined ? {} : {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`fake ${path}: ${r.status} ${await r.text()}`);
  return r.json();
}

function followUp(context, message, then) {
  if (!then) return;
  if (then.toolResults) {
    const calls = message.content.filter((c) => c.type === "toolCall");
    calls.forEach((call, n) => context.messages.push({
      role: "toolResult",
      toolCallId: call.id,
      toolName: call.name,
      content: [{ type: "text", text: then.toolResults[n] ?? `result ${n}` }],
      isError: false,
      timestamp: 0,
    }));
  }
  if (then.user) context.messages.push({ role: "user", content: then.user, timestamp: 0 });
}

async function runCase(c) {
  const model = {
    id: c.modelId,
    name: c.modelId,
    api: c.api,
    provider: "keyconnect",
    baseUrl: c.baseUrl,
    reasoning: Boolean(c.reasoning),
    input: ["text"],
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    contextWindow: 1000000,
    maxTokens: 32000,
  };
  const context = structuredClone(c.context);
  const turns = [];
  for (const turn of c.turns) {
    await fake("/_reset", {});
    for (const rule of turn.rules) await fake("/_control", rule);
    tap = { base: new URL(c.baseUrl).origin, mode: c.mode ?? "stream", log: [], pending: [] };
    let message = null;
    let error = null;
    try {
      message = await complete(model, context, {
        apiKey: c.apiKey,
        signal: AbortSignal.timeout(TIMEOUT),
        ...(c.options ?? {}),
      });
    } catch (e) {
      error = String(e?.stack ?? e);
    }
    await Promise.all(tap.pending);
    const record = { message, upstream: await fake("/_requests"), client: tap.log, error };
    tap = null;
    turns.push(record);
    if (c.mode === "nonstream" || !message || message.stopReason === "error" || message.stopReason === "aborted") break;
    context.messages.push(message);
    followUp(context, message, turn.then);
  }
  return { id: c.id, turns };
}

for (const c of input.cases) {
  let out;
  try {
    out = await runCase(c);
  } catch (e) {
    out = { id: c.id, turns: [], crash: String(e?.stack ?? e) };
  }
  appendFileSync(input.out, `${JSON.stringify(out)}\n`);
}
