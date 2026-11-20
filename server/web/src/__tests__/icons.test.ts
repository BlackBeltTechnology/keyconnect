// Brand icons: index.html links the favicon, apple-touch-icon, manifest and theme colours, and every linked file
// exists in public/ (Vite copies public/ to the dist root, which keyconnect-api serves at /).
import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const web = resolve(__dirname, "../..");
const doc = new DOMParser().parseFromString(readFileSync(resolve(web, "index.html"), "utf8"), "text/html");
const publicFile = (href: string) => resolve(web, "public", href.replace(/^\//, ""));
const link = (rel: string) => [...doc.querySelectorAll(`link[rel="${rel}"]`)].map((l) => l.getAttribute("href")!);

describe("brand icons", () => {
  it("links favicon (ico + svg), apple-touch-icon and manifest that exist in public/", () => {
    expect(link("icon")).toEqual(["/favicon.ico", "/favicon.svg"]);
    expect(link("apple-touch-icon")).toEqual(["/apple-touch-icon.png"]);
    expect(link("manifest")).toEqual(["/manifest.webmanifest"]);
    for (const href of [...link("icon"), ...link("apple-touch-icon"), ...link("manifest")]) {
      expect(existsSync(publicFile(href)), href).toBe(true);
    }
  });

  it("sets a theme colour for light and dark", () => {
    const media = [...doc.querySelectorAll('meta[name="theme-color"]')].map((m) => m.getAttribute("media"));
    expect(media).toEqual(["(prefers-color-scheme: light)", "(prefers-color-scheme: dark)"]);
  });

  it("manifest lists 192, 512 and a maskable icon, all present", () => {
    const manifest = JSON.parse(readFileSync(publicFile("/manifest.webmanifest"), "utf8"));
    const sizes = manifest.icons.map((i: { sizes: string }) => i.sizes);
    expect(sizes).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(manifest.icons.some((i: { purpose?: string }) => i.purpose === "maskable")).toBe(true);
    for (const icon of manifest.icons) expect(existsSync(publicFile(icon.src)), icon.src).toBe(true);
  });

  it("favicon.ico holds 16, 32 and 48 px images", () => {
    const ico = readFileSync(publicFile("/favicon.ico"));
    expect(ico.readUInt16LE(2)).toBe(1);
    const sizes = Array.from({ length: ico.readUInt16LE(4) }, (_, i) => ico.readUInt8(6 + 16 * i));
    expect(sizes).toEqual([16, 32, 48]);
  });
});
