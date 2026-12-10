// Package shape: spec "One installable pi package" (task 4.1) and design D7.
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const PKG = resolve(import.meta.dirname, "../../../pi-provider");
const pkg = JSON.parse(readFileSync(resolve(PKG, "package.json"), "utf8"));
const tests = JSON.parse(readFileSync(resolve(import.meta.dirname, "../../package.json"), "utf8"));

describe("package.json", () => {
  it("name, extension, keyword, public access", () => {
    assert.equal(pkg.name, "@blackbelt-technology/pi-keyconnect");
    assert.deepEqual(pkg.pi.extensions, ["./src/index.ts"]);
    assert.ok(pkg.keywords.includes("pi-package"));
    assert.equal(pkg.publishConfig.access, "public");
    assert.equal(pkg.type, "module");
  });
  it("host packages are '*' peer dependencies and nothing else is a dependency", () => {
    assert.deepEqual(pkg.peerDependencies, { "@earendil-works/pi-ai": "*", "@earendil-works/pi-coding-agent": "*" });
    for (const k of ["dependencies", "devDependencies", "optionalDependencies", "bundledDependencies", "bundleDependencies"]) assert.equal(pkg[k], undefined, k);
  });
  it("files lists only sources, README and LICENSE; they exist", () => {
    assert.deepEqual(pkg.files, ["src", "README.md", "LICENSE"]);
    for (const f of ["src/index.ts", "README.md", "LICENSE"]) assert.ok(existsSync(resolve(PKG, f)), f);
  });
  it("has no node_modules and no lockfile", () => {
    assert.ok(!existsSync(resolve(PKG, "node_modules")));
    assert.ok(!existsSync(resolve(PKG, "package-lock.json")));
  });
  it("the tests package pins pi coding agent and pi-ai exactly, to the same version", () => {
    const a = tests.dependencies["@earendil-works/pi-coding-agent"], b = tests.dependencies["@earendil-works/pi-ai"];
    assert.match(a, /^\d+\.\d+\.\d+$/);
    assert.equal(a, b);
  });
  it("the README names the oldest tested pi, equal to the pin", () => {
    const readme = readFileSync(resolve(PKG, "README.md"), "utf8");
    const pin = tests.dependencies["@earendil-works/pi-coding-agent"];
    assert.ok(readme.includes(`pi ${pin}`), `README mentions "pi ${pin}"`);
  });
});

describe("npm pack", () => {
  it("--dry-run packs exactly the listed files", () => {
    const out = JSON.parse(execFileSync("npm", ["pack", "--dry-run", "--json", "--ignore-scripts"], { cwd: PKG, encoding: "utf8" }));
    const files: string[] = out[0].files.map((f: { path: string }) => f.path).sort();
    const bad = files.filter((f) => !(f === "package.json" || f === "README.md" || f === "LICENSE" || f.startsWith("src/")));
    assert.deepEqual(bad, []);
    assert.ok(files.includes("src/index.ts") && files.includes("README.md") && files.includes("LICENSE"));
  });
});
