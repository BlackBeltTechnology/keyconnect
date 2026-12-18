// Minimal local fake of the KeyConnect HTTP surface the package talks to: GET /v1/models, POST /v1/responses
// (OpenAI Responses SSE) and POST /v1/chat/completions (Chat Completions SSE). Wire shapes follow
// tests/conformance/faux.py (renderers for the same two dialects). Records every request; answers scripted turns
// or scripted errors. Test helper only: the stack leg (test/conformance) uses the real gateway.
import { createServer, type IncomingMessage, type Server } from "node:http";

export type Turn = {
  thinking?: { text: string; signature?: string };
  text?: string;
  toolCall?: { id: string; name: string; args: Record<string, unknown> };
  usage?: { input: number; output: number };
};
export type Failure = { status: number; headers?: Record<string, string>; body?: unknown };
export type Hang = { hang: true };
export type Scripted = Turn | Failure | Hang;
export type Recorded = {
  method: string;
  path: string;
  headers: Record<string, string | string[] | undefined>;
  body: any;
  raw: string;
};
export type Fake = {
  url: string;
  requests: Recorded[];
  /** next answers for POST model requests (any path), consumed in order, the last one repeats; assigning restarts */
  script: Scripted[];
  models: unknown;
  modelsStatus: number;
  /** when set, GET /v1/models answers 401 unless the bearer key is this one */
  validKey?: string;
  /** requests whose connection the client closed before the answer ended */
  aborted: number;
  /** device sign-in (`/api/device/start|poll`): the poll answers `pending` until `polls` reaches `answerAfter`, then
   * `answer` (approved hands out `key` once, then "expired"); `startStatus` other than 200 refuses the start */
  device: { answer: "approved" | "denied" | "expired"; answerAfter: number; key: string; polls: number; interval: number; startStatus: number; verificationUri?: string };
  close(): Promise<void>;
};

const isFailure = (s: Scripted): s is Failure => "status" in s;
const isHang = (s: Scripted): s is Hang => "hang" in s;

function sse(events: { event?: string; data: unknown }[]): string {
  return events
    .map((e) => (e.event ? `event: ${e.event}\n` : "") + `data: ${typeof e.data === "string" ? e.data : JSON.stringify(e.data)}\n\n`)
    .join("");
}

function responsesItems(t: Turn): any[] {
  const items: any[] = [];
  if (t.thinking) {
    items.push({
      type: "reasoning",
      id: "rs_0",
      summary: t.thinking.text ? [{ type: "summary_text", text: t.thinking.text }] : [],
      ...(t.thinking.signature ? { encrypted_content: t.thinking.signature } : {}),
    });
  }
  if (t.text !== undefined) {
    items.push({ type: "message", id: "msg_1", status: "completed", role: "assistant", content: [{ type: "output_text", text: t.text, annotations: [] }] });
  }
  if (t.toolCall) {
    items.push({ type: "function_call", id: "fc_2", call_id: t.toolCall.id, name: t.toolCall.name, arguments: JSON.stringify(t.toolCall.args), status: "completed" });
  }
  return items;
}

export function responsesSse(t: Turn, model: string): string {
  const u = t.usage ?? { input: 10, output: 5 };
  const output = responsesItems(t);
  const body = {
    id: "resp_fake", object: "response", created_at: 1763390000, status: "completed", model, output,
    usage: { input_tokens: u.input, output_tokens: u.output, total_tokens: u.input + u.output, input_tokens_details: { cached_tokens: 0 }, output_tokens_details: { reasoning_tokens: 0 } },
  };
  const head = { ...body, status: "in_progress", output: [], usage: null };
  const ev: any[] = [{ type: "response.created", response: head }, { type: "response.in_progress", response: head }];
  output.forEach((item, n) => {
    const partial = item.type === "message" ? { ...item, status: "in_progress", content: [] }
      : item.type === "reasoning" ? { ...item, summary: [] }
      : item.type === "function_call" ? { ...item, status: "in_progress", arguments: "" } : item;
    ev.push({ type: "response.output_item.added", output_index: n, item: partial });
    if (item.type === "message") {
      const text = item.content[0].text;
      const b = { output_index: n, item_id: item.id, content_index: 0 };
      ev.push({ type: "response.content_part.added", ...b, part: { type: "output_text", text: "", annotations: [] } });
      ev.push({ type: "response.output_text.delta", ...b, delta: text });
      ev.push({ type: "response.output_text.done", ...b, text });
      ev.push({ type: "response.content_part.done", ...b, part: item.content[0] });
    } else if (item.type === "reasoning") {
      item.summary.forEach((part: any, s: number) => {
        const b = { output_index: n, item_id: item.id, summary_index: s };
        ev.push({ type: "response.reasoning_summary_part.added", ...b, part: { type: "summary_text", text: "" } });
        ev.push({ type: "response.reasoning_summary_text.delta", ...b, delta: part.text });
        ev.push({ type: "response.reasoning_summary_text.done", ...b, text: part.text });
        ev.push({ type: "response.reasoning_summary_part.done", ...b, part });
      });
    } else if (item.type === "function_call") {
      const b = { output_index: n, item_id: item.id };
      ev.push({ type: "response.function_call_arguments.delta", ...b, delta: item.arguments });
      ev.push({ type: "response.function_call_arguments.done", ...b, arguments: item.arguments });
    }
    ev.push({ type: "response.output_item.done", output_index: n, item });
  });
  ev.push({ type: "response.completed", response: body });
  return sse(ev.map((e, n) => ({ event: e.type, data: { ...e, sequence_number: n } })));
}

export function chatSse(t: Turn, model: string): string {
  const u = t.usage ?? { input: 10, output: 5 };
  const base = { id: "chatcmpl-fake", object: "chat.completion.chunk", created: 1763390000, model };
  const deltas: any[] = [{ role: "assistant", content: "" }];
  if (t.thinking?.text) deltas.push({ reasoning_content: t.thinking.text });
  if (t.text) deltas.push({ content: t.text });
  if (t.toolCall) {
    deltas.push({ tool_calls: [{ index: 0, id: t.toolCall.id, type: "function", function: { name: t.toolCall.name, arguments: JSON.stringify(t.toolCall.args) } }] });
  }
  const out = deltas.map((d) => ({ data: { ...base, choices: [{ index: 0, delta: d, finish_reason: null }] } }));
  out.push({ data: { ...base, choices: [{ index: 0, delta: {}, finish_reason: t.toolCall ? "tool_calls" : "stop" }], usage: { prompt_tokens: u.input, completion_tokens: u.output, total_tokens: u.input + u.output } } as any });
  out.push({ data: "[DONE]" as any });
  return sse(out);
}

async function readBody(req: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(c as Buffer);
  return Buffer.concat(chunks).toString("utf8");
}

export async function startFake(opts: { models?: unknown } = {}): Promise<Fake> {
  let served = 0;
  let script: Scripted[] = [{ text: "ok" }];
  const fake: Fake = {
    url: "",
    requests: [],
    get script() { return script; },
    set script(next: Scripted[]) { script = next; served = 0; },
    models: opts.models ?? { object: "list", data: [] },
    modelsStatus: 200,
    aborted: 0,
    device: { answer: "approved", answerAfter: 1, key: "kc-from-device", polls: 0, interval: 1, startStatus: 200 },
    close: async () => {},
  };
  const server: Server = createServer(async (req, res) => {
    const raw = await readBody(req);
    let body: any;
    try { body = raw ? JSON.parse(raw) : undefined; } catch { body = undefined; }
    const path = (req.url ?? "").split("?")[0];
    fake.requests.push({ method: req.method ?? "", path, headers: req.headers, body, raw });
    if (req.method === "GET" && path === "/v1/models") {
      const refused = fake.validKey !== undefined && req.headers.authorization !== `Bearer ${fake.validKey}`;
      const status = refused ? 401 : fake.modelsStatus;
      res.writeHead(status, { "content-type": "application/json", "x-keyconnect-origin": "gateway" });
      res.end(JSON.stringify(status === 200 ? fake.models : { error: { message: "refused", code: "keyconnect_refused" } }));
      return;
    }
    if (req.method === "POST" && path === "/api/device/start") {
      const d = fake.device;
      res.writeHead(d.startStatus, { "content-type": "application/json" });
      res.end(JSON.stringify(d.startStatus !== 200 ? { error: { message: "nope" } } : {
        device_code: "dev-code-0123456789", user_code: "WDJB-MJHT", verification_uri: d.verificationUri ?? `${fake.url}/device`,
        expires_in: 600, interval: d.interval,
      }));
      return;
    }
    if (req.method === "POST" && path === "/api/device/poll") {
      const d = fake.device;
      d.polls++;
      let out: Record<string, unknown> = { status: "pending" };
      if (body?.device_code !== "dev-code-0123456789" || d.polls > d.answerAfter + 1) out = { status: "expired" };
      else if (d.polls === d.answerAfter + 1) {
        out = d.answer === "approved" ? { status: "approved", api_key: d.key, name: `pi on ${body?.device ?? "x"}`, server: fake.url } : { status: d.answer };
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify(out));
      return;
    }
    if (req.method === "POST" && (path === "/v1/responses" || path === "/v1/chat/completions")) {
      const next = script[Math.min(served, script.length - 1)];
      served++;
      if (isHang(next)) {
        res.writeHead(200, { "content-type": "text/event-stream", "x-keyconnect-origin": "gateway" });
        res.write(": hold\n\n");
        req.on("close", () => { fake.aborted++; });
        res.on("close", () => { fake.aborted++; });
        return;
      }
      if (isFailure(next)) {
        res.writeHead(next.status, { "content-type": "application/json", ...(next.headers ?? {}) });
        res.end(JSON.stringify(next.body ?? { error: { message: "fail", code: "fake_failure" } }));
        return;
      }
      res.writeHead(200, { "content-type": "text/event-stream", "x-keyconnect-origin": "gateway" });
      res.end(path === "/v1/responses" ? responsesSse(next, body?.model ?? "m") : chatSse(next, body?.model ?? "m"));
      return;
    }
    res.writeHead(404, { "content-type": "application/json" });
    res.end(JSON.stringify({ error: { message: "not found" } }));
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const port = (server.address() as { port: number }).port;
  fake.url = `http://127.0.0.1:${port}`;
  fake.close = () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return fake;
}
