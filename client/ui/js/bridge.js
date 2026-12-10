// Transport between the bundled view and the Rust core. In the app, commands go through Tauri `invoke` and every
// `/api/app/*` call is made by Rust (bearer token, X-KeyConnect-App). In a plain browser (L3 tests, previews) the
// same calls go to `/api/app/*` on the page origin (a fake API) and shell commands are recorded in `kcCalls`
// (tests may answer one with `kcReplies[cmd]`).
const T = globalThis.__TAURI__;
const listeners = {};

export const inApp = !!T;

export function on(name, fn) {
  if (T) T.event.listen(name, (e) => fn(e.payload));
  (listeners[name] ||= []).push(fn);
}

const emit = (name, payload) => (listeners[name] || []).forEach((fn) => fn(payload));

// No server address is compiled in (desktop-client "Generic installer"): tests set `kcStatus`.
const DEFAULT_STATUS = {
  setup: false, server: null, host: "", footer: "connected", footer_text: "", waiting: 0, notices: [], must_update: false, features: [],
  theme: "system", device_label: "", os_name: "This computer", autostart: true, pending_link: null, accounts: [],
};

async function webCall(cmd, args) {
  if (cmd === "api") {
    const r = await fetch(args.path, {
      method: args.method,
      headers: args.body === undefined ? {} : { "content-type": "application/json" },
      body: args.body === undefined ? undefined : JSON.stringify(args.body),
    });
    const text = await r.text();
    const data = text ? JSON.parse(text) : null;
    if (!r.ok) throw { status: r.status, message: data?.error?.message, type: data?.error?.type };
    return data;
  }
  globalThis.kcCalls.push({ cmd, args });
  if (globalThis.kcReplies?.[cmd]) return globalThis.kcReplies[cmd](args);
  if (cmd === "status") return { ...DEFAULT_STATUS, ...globalThis.kcStatus };
  if (cmd === "check_server") return { server: `https://${args.address}`, host: args.address };
  if (cmd === "connect_login") return webCall("api", { method: "POST", path: "/api/app/logins", body: args.body });
  return null;
}

if (!T) {
  globalThis.kcCalls = [];
  // Test hook: push a shell event (`kc://status`, `kc://event`, `kc://go`, `kc://refresh`) into the view.
  globalThis.kcBridge = { emit };
}

export const call = (cmd, args = {}) => (T ? T.core.invoke(cmd, args) : webCall(cmd, args));
export const api = (method, path, body) => call("api", body === undefined ? { method, path } : { method, path, body });
