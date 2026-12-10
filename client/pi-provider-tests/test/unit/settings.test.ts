// Key string and server address: spec "Key sources", "Server address sources", "The key goes only to its server".
// Design D3.
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { writeFileSync } from "node:fs";
import { withEnv } from "../helpers/env.ts";
import { KEY_REFUSED, LOGIN_REFUSED, NO_SERVER, noServerAt, normaliseServer, resolveServer, splitKey } from "../../../pi-provider/src/settings.ts";

describe("the <server>|<key> string", () => {
  it("a signed-in key splits into server and bare key", () =>
    assert.deepEqual(splitKey("https://kc.example.com|kc-key"), { server: "https://kc.example.com", key: "kc-key" }));
  it("a loopback http server splits too", () =>
    assert.deepEqual(splitKey("http://127.0.0.1:8080|kc-key"), { server: "http://127.0.0.1:8080", key: "kc-key" }));
  it("a bare key has no server", () => assert.deepEqual(splitKey("kc-key"), { key: "kc-key" }));
  it("a bare key containing | is not taken for a server", () => assert.deepEqual(splitKey("ab|cd"), { key: "ab|cd" }));
  it("only the first | separates", () =>
    assert.deepEqual(splitKey("https://kc.example.com|a|b"), { server: "https://kc.example.com", key: "a|b" }));
  it("undefined and empty give an empty key", () => {
    assert.deepEqual(splitKey(undefined), { key: "" });
    assert.deepEqual(splitKey(""), { key: "" });
  });
  it("a key starting with ! is just a string", () => assert.deepEqual(splitKey("!echo hi"), { key: "!echo hi" }));
});

describe("server address rules", () => {
  it("accepts https and strips / and /v1", () => {
    assert.equal(normaliseServer("https://kc.example.com"), "https://kc.example.com");
    assert.equal(normaliseServer("https://kc.example.com/"), "https://kc.example.com");
    assert.equal(normaliseServer("https://kc.example.com/v1"), "https://kc.example.com");
    assert.equal(normaliseServer("https://kc.example.com/v1/"), "https://kc.example.com");
  });
  it("keeps a port", () => assert.equal(normaliseServer("https://kc.example.com:8443/v1"), "https://kc.example.com:8443"));
  it("accepts http only to localhost, 127.0.0.1 and [::1]", () => {
    assert.equal(normaliseServer("http://localhost:8080"), "http://localhost:8080");
    assert.equal(normaliseServer("http://127.0.0.1:8080/v1"), "http://127.0.0.1:8080");
    assert.equal(normaliseServer("http://[::1]:8080"), "http://[::1]:8080");
  });
  it("refuses plain http elsewhere and names https", () =>
    assert.throws(() => normaliseServer("http://kc.example.com"), /https/));
  it("refuses any other path, query, fragment, credentials, scheme", () => {
    for (const bad of ["https://kc.example.com/api", "https://kc.example.com/v1/models", "https://kc.example.com/?a=1",
      "https://kc.example.com/#x", "https://user@kc.example.com", "ftp://kc.example.com", "kc.example.com", ""]) {
      assert.throws(() => normaliseServer(bad), /KeyConnect/, bad);
    }
  });
});

describe("server address sources", () => {
  it("variable: a copied /v1 address is normalised", () =>
    withEnv({ KEYCONNECT_BASE_URL: "https://kc.example.com/v1" }, () => assert.equal(resolveServer(), "https://kc.example.com")));
  it("local test stack", () =>
    withEnv({ KEYCONNECT_BASE_URL: "http://localhost:8080" }, () => assert.equal(resolveServer(), "http://localhost:8080")));
  it("no address fails with the no-server text", () =>
    withEnv({}, () => assert.throws(() => resolveServer(), { message: NO_SERVER })));
  it("has the exact no-server text", () =>
    assert.equal(NO_SERVER, "KeyConnect: no server address. Run /login keyconnect or set KEYCONNECT_BASE_URL."));
  it("has the exact refused-key texts", () => {
    assert.equal(KEY_REFUSED, "KeyConnect: the key was refused. Run /login keyconnect with a new key from the API access page.");
    assert.equal(LOGIN_REFUSED, "KeyConnect refused the key. Create a new key on the API access page.");
    assert.equal(noServerAt("https://x.example.com"), "No KeyConnect server at https://x.example.com");
  });
  it("an empty variable counts as unset", () =>
    withEnv({ KEYCONNECT_BASE_URL: "  " }, () => assert.throws(() => resolveServer(), { message: NO_SERVER })));
  it("plain http to another host is refused, naming https", () =>
    withEnv({ KEYCONNECT_BASE_URL: "http://kc.example.com" }, () => assert.throws(() => resolveServer(), /https/)));
  it("a keyconnect.json in the agent directory is not read", () =>
    withEnv({}, (dir) => {
      writeFileSync(join(dir, "keyconnect.json"), JSON.stringify({ baseUrl: "https://kc.example.com" }));
      process.env.PI_CODING_AGENT_DIR = dir;
      try { assert.throws(() => resolveServer(), { message: NO_SERVER }); } finally { delete process.env.PI_CODING_AGENT_DIR; }
    }));
});
