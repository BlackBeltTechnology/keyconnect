// Ana's browser (Chromium of /usr/local/bin/kc-browser, attached over CDP, so xdg-open opens tabs in the same one).
// browser.mjs download <origin> <deb|AppImage>   sign in on the website, Desktop app page, download; prints the file name
// browser.mjs signin                             the tab the app opened: sign in if asked, wait for the "signed in" page
import { createRequire } from "node:module";
import { readdirSync } from "node:fs";
const { chromium } = createRequire("/opt/pw/")("playwright");

const [, , what, origin, format] = process.argv;
const { KC_USER: user, KC_PASSWORD: password, SHOTS: shots, HOME } = process.env;
const browser = await chromium.connectOverCDP("http://127.0.0.1:9222");
const context = browser.contexts()[0];
const downloads = `${HOME}/Downloads`;

const login = async (page) => {
  await page.locator("#username").fill(user);
  if (!(await page.locator("#password").isVisible())) await page.locator("#kc-login").click();
  await page.locator("#password").fill(password);
  await page.screenshot({ path: `${shots}/web-sign-in.png` });
  await page.locator("#kc-login").click();
};
const until = async (what, probe) => {
  for (let i = 0; i < 100; i++) { const hit = await probe(); if (hit) return hit; await new Promise((r) => setTimeout(r, 300)); }
  for (const p of context.pages()) console.error(p.url(), (await p.locator("body").innerText().catch(() => "")).slice(0, 400));
  throw new Error(`browser: no ${what}`);
};

if (what === "download") {
  // Playwright redirects downloads to a temp folder; the person's browser saves to ~/Downloads.
  await (await browser.newBrowserCDPSession()).send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  const page = context.pages()[0] ?? (await context.newPage());
  await page.goto(`${origin}/download`);
  const title = page.getByRole("heading", { name: "Desktop app", level: 1 });
  await until("Desktop app page", async () => {
    if (await title.isVisible()) return true;
    if (await page.locator("#username").isVisible()) await login(page);
    const later = page.getByRole("button", { name: "Not now" }).or(page.getByRole("link", { name: "Not now" }));
    if (await later.isVisible()) await later.click();
    return false;
  });
  await page.locator('[data-action="dl-os"]', { hasText: "Linux" }).click();
  await page.screenshot({ path: `${shots}/web-desktop-app.png`, fullPage: true });
  await page.locator("#all-downloads > summary").click();
  await page.locator("#all-downloads tbody tr", { hasText: `.${format}` }).getByRole("link", { name: "Download" }).click();
  const name = await until("download", () => readdirSync(downloads).find((f) => f.endsWith(`.${format}`)));
  await page.screenshot({ path: `${shots}/web-downloaded.png`, fullPage: true });
  console.log(name);
} else {
  const page = await until("sign-in tab", () => context.pages().find((p) => /openid-connect|127\.0\.0\.1|\[::1\]/.test(p.url())));
  await until("signed in page", async () => {
    if (/^http:\/\/(127\.0\.0\.1|\[::1\])/.test(page.url())) return true;
    if (await page.locator("#username, #password").first().isVisible()) await login(page);
    return false;
  });
  await page.waitForLoadState();
  console.log((await page.locator("body").innerText()).replace(/\s+/g, " "));
  await page.screenshot({ path: `${shots}/browser-signed-in.png` });
}
process.exit(0);
