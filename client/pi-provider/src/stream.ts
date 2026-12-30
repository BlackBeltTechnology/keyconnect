// The `keyconnect` API: one stream function that sends each model to one of pi's built-in clients (design D2).
// A signed-in key goes only to its own server, any other key only to KEYCONNECT_BASE_URL (design D3).
import { createAssistantMessageEventStream } from "@earendil-works/pi-ai";
import type { AssistantMessage, AssistantMessageEventStream, Model, SimpleStreamOptions } from "@earendil-works/pi-ai";
import { dialectOf } from "./models.ts";
import { NO_KEY, normaliseServer, resolveServer, splitKey } from "./settings.ts";

export const COMPAT_MISSING =
  "KeyConnect needs a pi that provides pi-ai/compat (tested on 1.8). Use that pi, or a KeyConnect pi package release that supports your pi.";

const ORIGIN_HEADER = "x-keyconnect-origin";
const LABEL = " (KeyConnect)";

type Client = { streamSimple(model: any, context: any, options?: any): AsyncIterable<any> };
type Compat = { openAIResponsesApi(): Client; openAICompletionsApi(): Client };
export type LoadCompat = () => Promise<Compat>;

/** `@earendil-works/pi-ai/compat` is imported only when a request needs it, so a pi without it still registers. */
const loadCompat: LoadCompat = () => import("@earendil-works/pi-ai/compat") as Promise<Compat>;

const debugOn = () => !!process.env.KEYCONNECT_DEBUG;
/** Status and origin only: never the key, a body or a header value other than the origin. */
function debug(line: string): void {
  if (debugOn()) process.stderr.write(`keyconnect: ${line}\n`);
}

function errorMessageOf(model: Model<any>, text: string, aborted: boolean): AssistantMessage {
  return {
    role: "assistant",
    content: [],
    api: model.api,
    provider: model.provider,
    model: model.id,
    usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } },
    stopReason: aborted ? "aborted" : "error",
    errorMessage: text,
    timestamp: Date.now(),
  } as AssistantMessage;
}

export function createStreamSimple(load: LoadCompat = loadCompat) {
  return function streamSimple(model: Model<any>, context: any, options?: SimpleStreamOptions): AssistantMessageEventStream {
    const out = createAssistantMessageEventStream();
    let ended = false;
    const push = (event: any) => {
      if (ended) return;
      out.push(event);
      if (event.type === "done" || event.type === "error") {
        ended = true;
        out.end();
      }
    };
    const fail = (text: string) => {
      const aborted = options?.signal?.aborted === true;
      push({ type: "error", reason: aborted ? "aborted" : "error", error: errorMessageOf(model, aborted ? "Request aborted" : text, aborted) });
    };

    (async () => {
      const { key, server: signedIn } = splitKey(options?.apiKey);
      if (!key) throw new Error(NO_KEY);
      const server = signedIn ? normaliseServer(signedIn) : resolveServer();
      let compat: Compat;
      try {
        compat = await load();
      } catch {
        throw new Error(COMPAT_MISSING);
      }
      const kind = dialectOf(server, model.id, (model as any).recommendedApi);
      const client = kind === "chat_completions" ? compat.openAICompletionsApi() : compat.openAIResponsesApi();
      let last: { status: number; origin: string | undefined } | undefined;
      const inner = {
        ...options,
        apiKey: key,
        // the conversation: pi's clients name it only sometimes (Chat Completions: never); without it KeyConnect goes by
        // the first message, and providers such as OpenCode need one id per conversation
        headers: options?.sessionId ? { "session-id": options.sessionId, ...options.headers } : options?.headers,
        onResponse: async (response: { status: number; headers?: Record<string, string> }, m: unknown) => {
          await options?.onResponse?.(response as any, m as any);
          last = { status: response.status, origin: response.headers?.[ORIGIN_HEADER] };
          debug(`response ${response.status} origin=${last.origin ?? "none"}`);
        },
      };
      // the copy keeps api "keyconnect" (pi drops thinking signatures stored under another api)
      const copy = { ...model, baseUrl: `${server}/v1` };
      for await (const event of client.streamSimple(copy, context, inner)) {
        if (event.type === "error" && last?.origin === "gateway") {
          push({ ...event, error: { ...event.error, errorMessage: `${event.error.errorMessage ?? ""}${LABEL}` } });
        } else {
          push(event);
        }
        if (ended) return;
      }
      if (!ended) fail("KeyConnect: the stream ended without a result.");
    })().catch((e: unknown) => fail(e instanceof Error ? e.message : String(e)));

    return out;
  };
}
