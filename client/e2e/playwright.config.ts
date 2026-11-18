import { defineConfig } from "@playwright/test";

// L3 checks of the bundled desktop view (client/ui) in a browser with a fake /api/app/* (desktop-client
// "Desktop verification split"). Tray, popover and notifications are the manual checklist.
export default defineConfig({
  testDir: ".",
  webServer: { command: "python3 -m http.server 4798 --bind 127.0.0.1 --directory ../ui", url: "http://127.0.0.1:4798/index.html", reuseExistingServer: true },
  use: { baseURL: "http://127.0.0.1:4798", viewport: { width: 420, height: 640 } },
  projects: [
    { name: "dark", use: { colorScheme: "dark" } },
    { name: "light", use: { colorScheme: "light" } },
    { name: "contrast", use: { colorScheme: "dark", contrast: "more" } },
  ],
});
