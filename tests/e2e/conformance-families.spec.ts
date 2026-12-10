// WP-gateway-conformance L3 (task 4.29, F110), real stack: the families failing their live `openai-responses`
// conformance run ship in the keyconnect-api image (`/usr/share/keyconnect/chat-completions-families.json`, the
// `KEYCONNECT_CHAT_FAMILIES_FILE` default; the release build copies in what `conformance_families.py` wrote). A failing run, then a passing one, is simulated by writing that
// file in the running api container (what the next release image carries; the route reads it on every request),
// and the real API access page is loaded after each.
import { expect, signInAs, test } from "./fixtures";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
// the slot's stack (ops/test-stack.sh N): compose over its exported module configs; "--profile replicas" keeps the
// argument shape (an inactive profile)
const SLOT = (process.env.COMPOSE_PROJECT_NAME ?? "keyconnect-s0").split("-s").pop() ?? "0";
const COMPOSE = [join(ROOT, "ops/test-stack.sh"), SLOT, "--profile", "replicas"];
const FILE = "/usr/share/keyconnect/chat-completions-families.json";

function release(families: string[]) {
  const write = `import json, sys; open("${FILE}", "w").write(json.dumps(sys.argv[1:]) + "\\n")`;
  execFileSync(COMPOSE[0], [...COMPOSE.slice(1), "exec", "-T", "-u", "root", "keyconnect-api", "/venv/bin/python", "-c", write, ...families], { cwd: ROOT, stdio: "pipe" });
}

test("4.29 F110 Kimi listed after its failing openai-responses run, gone after a passing run", async ({ page }, info) => {
  test.skip(info.project.name !== "light", "one real-stack run is enough (the file is stack-wide)");
  try {
    release(["Kimi"]); // conformance_families.py output of a run where Kimi's responses test failed
    await signInAs(page, undefined, "/api-access");
    await expect(page.getByRole("region", { name: "Endpoint" }).getByText("Use chat completions for Kimi.")).toBeVisible(); // the pi snippet repeats it
    await expect(page.getByText(/OpenAI Responses for every model except Kimi/)).toBeVisible();

    release([]); // a later run passes
    await page.reload();
    await expect(page.locator("main h1")).toHaveText("API access");
    await expect(page.locator("main")).not.toContainText(/chat completions for|except/);
  } finally {
    release([]);
  }
});
