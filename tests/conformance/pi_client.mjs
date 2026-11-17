// Drives pi's own client (pi-ai) once and prints the final AssistantMessage as JSON on stdout.
// Input on stdin: {"api": "openai-responses", "baseUrl", "apiKey", "modelId", "context": {...}, "options": {...}}
import { complete } from "@earendil-works/pi-ai/compat";

const input = JSON.parse(await new Promise((resolve) => {
  let data = "";
  process.stdin.on("data", (c) => (data += c)).on("end", () => resolve(data));
}));

const model = {
  id: input.modelId,
  name: input.modelId,
  api: input.api,
  provider: "keyconnect",
  baseUrl: input.baseUrl,
  reasoning: Boolean(input.reasoning),
  input: ["text"],
  cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  contextWindow: 200000,
  maxTokens: 8192,
};

const message = await complete(model, input.context, { apiKey: input.apiKey, ...(input.options ?? {}) });
process.stdout.write(JSON.stringify(message));
