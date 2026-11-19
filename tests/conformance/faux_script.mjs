// Faux scripts as pi-ai builds them: every scripted model reply is an AssistantMessage made by pi-ai's own faux
// helpers (fauxText, fauxThinking, fauxToolCall, fauxAssistantMessage). Signatures and redaction are set on the
// thinking block the way pi-ai's providers fill them (`thinkingSignature`, `redacted`).
// CLI: stdin {"scripts": [spec, ...]} -> stdout [AssistantMessage, ...]
// spec: {"blocks": [["text", t] | ["thinking", t, {signature?, redacted?}] | ["toolCall", name, args, id]],
//        "stopReason"?: "stop" | "toolUse" | "length", "usage"?: {"input", "output"}}
import { fauxAssistantMessage, fauxText, fauxThinking, fauxToolCall } from "@earendil-works/pi-ai";

export function script(spec) {
  const blocks = spec.blocks.map(([kind, ...rest]) => {
    if (kind === "text") return fauxText(rest[0]);
    if (kind === "thinking") {
      const [text, extra = {}] = rest;
      const block = fauxThinking(text);
      if (extra.signature !== undefined) block.thinkingSignature = extra.signature;
      if (extra.redacted) block.redacted = true;
      return block;
    }
    if (kind === "toolCall") return fauxToolCall(rest[0], rest[1], { id: rest[2] });
    throw new Error(`unknown faux block ${kind}`);
  });
  const hasCall = blocks.some((b) => b.type === "toolCall");
  const message = fauxAssistantMessage(blocks, {
    stopReason: spec.stopReason ?? (hasCall ? "toolUse" : "stop"),
    timestamp: 0,
  });
  const u = spec.usage ?? { input: 12, output: 7 };
  message.usage = { ...message.usage, input: u.input, output: u.output, totalTokens: u.input + u.output };
  return message;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  let data = "";
  for await (const c of process.stdin) data += c;
  process.stdout.write(JSON.stringify(JSON.parse(data).scripts.map(script)));
}
