// L1: the plugin's order sentence reads keyconnect-api's answers, whose objects come with sorted keys
// ({"dir", "key"}); key order must not turn a named strategy into "custom" (stream F, found by the stack L3).
import { expect, test } from "vitest";
import { orderSentence, parts } from "../plugin/views.js";

test("a strategy with sorted keys is still that strategy", () => {
  const expiring = [{ dir: "asc", key: "reset" }, { dir: "desc", key: "headroom" }];
  expect(parts(expiring).mode).toBe("expiring");
  expect(orderSentence(expiring)).toBe("Expiring tokens first");
  expect(parts([{ dir: "desc", key: "headroom" }, { dir: "asc", key: "reset" }]).mode).toBe("room");
});
