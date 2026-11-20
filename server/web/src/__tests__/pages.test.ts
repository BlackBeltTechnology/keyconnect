// L1: API access and Desktop app pages (spec web-frontend).
import { afterEach, expect, test, vi } from "vitest";
import { detectOS, verifyCommands } from "../views/download.js";
import { DOWNLOADS } from "../api/mock.js";
import { open, text, click, byText } from "./harness";

afterEach(() => vi.restoreAllMocks());

test("E411 Copy base URL copies https://<domain>/v1 and shows the toast", async () => {
  const writeText = vi.fn();
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [] } });
  await click(document.querySelector('[title="Copy base URL"]'));
  expect(writeText).toHaveBeenCalledWith("https://kc.test.example/v1");
  expect(text()).toContain("Copied to clipboard");
  expect(text()).toContain("GET /v1/models");
  expect(text()).toContain("anthropic/claude-sonnet-4-5");
  vi.unstubAllGlobals();
});

test("E412 families failing openai-responses are listed for chat completions and excluded from the recommendation", async () => {
  await open("/api-access", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: ["Kimi"] } });
  expect(text()).toContain("Use chat completions for Kimi.");
  expect(text()).toContain("for every model except Kimi.");
  await open("/api-access");
  expect(text()).not.toMatch(/chat completions for/);
  expect(text()).not.toContain("except");
});

test("E413 new key: full key shown once in the dialog, the list shows only prefixes afterwards", async () => {
  const mock = await open("/api-access");
  await click(byText("button", "New key"));
  (document.getElementById("key-name") as HTMLInputElement).value = "ci";
  document.getElementById("new-key-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 10));
  const dialog = document.querySelector(".modal")!.textContent!;
  expect(dialog).toContain("Key created");
  expect(dialog).toContain("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  expect(dialog).toContain("Copy it now, it won't be shown again.");
  await click(byText(".modal button", "Done"));
  await new Promise((r) => setTimeout(r, 10));
  expect(document.querySelector(".modal")).toBeNull();
  expect(document.body.innerHTML).not.toContain("sk-kc-N3w9xTqL2vR8mZ4pB7cY1dF6");
  expect(text()).toContain("sk-kc-N3w9…");
  expect(mock.state.calls.filter((c) => c === "GET /api/web/keys").length).toBe(2);
});

test("revoke: success says within a minute and shows Revoked; X401 failure keeps the key Active", async () => {
  const mock = await open("/api-access");
  const row = () => byText("tr", /^laptop/)!;
  await click(row().querySelector('[data-action="api-revoke"]'));
  await new Promise((r) => setTimeout(r, 10));
  expect(text()).toContain("laptop stops working within a minute.");
  expect(row().textContent).toContain("Revoked");
  expect(mock.state.calls).toContain("DELETE /api/web/keys/k-1");

  await open("/api-access", { revokeKey: () => ({ status: 502, body: { error: { type: "keyconnect_upstream", message: "LiteLLM 500" } } }) });
  await click(row().querySelector('[data-action="api-revoke"]'));
  await new Promise((r) => setTimeout(r, 10));
  expect(text()).not.toContain("laptop stops working within a minute.");
  expect(text()).toContain("Could not revoke the key");
  expect(row().textContent).toContain("Active");
});

test("E417/E4012 OS detection: macOS both CPUs, Windows ARM64, Linux aarch64, phones and ChromeOS", () => {
  expect(detectOS("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15")).toBe("macos");
  expect(detectOS("Mozilla/5.0 (Windows NT 10.0; ARM64) AppleWebKit/537.36")).toBe("windows");
  expect(detectOS("Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36")).toBe("linux");
  expect(detectOS("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36")).toBeNull();
  expect(detectOS("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")).toBeNull();
  expect(detectOS("Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36")).toBeNull();
});

const ua = (s: string) => vi.spyOn(navigator, "userAgent", "get").mockReturnValue(s);

test("E417 Windows ARM64 gets the x64 installer with an ARM64 link; Linux aarch64 gets the x86_64 AppImage; macOS Apple silicon with an Intel link", async () => {
  ua("Mozilla/5.0 (Windows NT 10.0; ARM64)");
  await open("/download");
  expect(byText("a", "Download for Windows")?.getAttribute("href")).toMatch(/^\/downloads\/0\.9\.0\/KeyConnect-Setup-0\.9\.0-x64\.exe\?/);
  expect(byText("a", "Download the ARM64 installer")?.getAttribute("href")).toContain("KeyConnect-Setup-0.9.0-arm64.exe");
  expect(text()).toContain("KeyConnect-0.9.0-arm64-portable.zip");
  ua("Mozilla/5.0 (X11; Linux aarch64)");
  await open("/download");
  expect(byText("a", "Download for Linux")?.getAttribute("href")).toContain("KeyConnect-0.9.0-x64.AppImage");
  for (const f of ["keyconnect_0.9.0_arm64.deb", "KeyConnect-0.9.0-arm64.AppImage"]) expect(text()).toContain(f);
  ua("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  await open("/download");
  expect(byText("a", "Download for macOS")?.getAttribute("href")).toContain("KeyConnect-0.9.0-arm64.dmg");  // Safari reports "Intel" on Apple silicon too
  expect(byText("a", "Download the Intel .dmg")?.getAttribute("href")).toContain("KeyConnect-0.9.0-x64.dmg");
});

test("E4012 unsupported OS: no OS selected, note above the table, all 10 installers", async () => {
  ua("Mozilla/5.0 (Linux; Android 14; Pixel 8)");
  await open("/download");
  expect(document.querySelector('[data-action="dl-os"][aria-pressed="true"]')).toBeNull();
  expect(text()).toContain("not available for this device");
  const note = byText(".alert", /not available for this device/)!;
  const table = document.getElementById("all-downloads")!;
  expect(note.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(table.querySelectorAll("tbody tr").length).toBe(10);
});

test("E419 Linux verify commands and E420 Open in app carries only the server address", async () => {
  expect(verifyCommands(DOWNLOADS.installers)).toEqual([
    "gpg --verify KeyConnect-0.9.0-x64.AppImage.asc KeyConnect-0.9.0-x64.AppImage",
    "gpg --verify KeyConnect-0.9.0-arm64.AppImage.asc KeyConnect-0.9.0-arm64.AppImage",
    "gpg --verify keyconnect_0.9.0_amd64.deb.asc keyconnect_0.9.0_amd64.deb",
    "gpg --verify keyconnect_0.9.0_arm64.deb.asc keyconnect_0.9.0_arm64.deb",
  ]);
  ua("Mozilla/5.0 (X11; Linux x86_64)");
  await open("/download", { access: { base_url: "https://kc.test.example/v1", key_prefix: "sk-kc-", chat_completions_families: [] } });
  expect(text()).toContain(DOWNLOADS.gpg_fingerprint);
  expect(byText("a", "Open in app")?.getAttribute("href")).toBe("keyconnect://open?server=https://kc.test.example");
});

test("E421 Connect to this server: address, user and group, update line per OS", async () => {
  ua("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  await open("/download");
  const panel = () => byText("section.panel", /Connect to this server/)!.textContent!.replace(/\s+/g, " ");
  expect(panel()).toContain("keyconnect.example.com");
  expect(panel()).toContain("Ana Lima · platform");
  const updates = () => byText("dt", "Updates")!.nextElementSibling!.textContent;
  expect(updates()).toBe("Automatic, from this server");
  await click(byText('[data-action="dl-os"]', "Linux"));
  expect(updates()).toBe("AppImage: Automatic, from this server. .deb: Download new versions from this page.");
});
