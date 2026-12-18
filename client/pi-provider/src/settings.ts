// Server address rules, the `<server>|<key>` split and the fixed texts (design D3). Nothing here logs or writes a key.
export const NO_KEY = "KeyConnect: no API key. Run /login keyconnect or set KEYCONNECT_API_KEY.";
export const NO_SERVER = "KeyConnect: no server address. Run /login keyconnect or set KEYCONNECT_BASE_URL.";
export const KEY_REFUSED = "KeyConnect: the key was refused. Run /login keyconnect with a new key from the API access page.";
export const LOGIN_REFUSED = "KeyConnect refused the key. Create a new key on the API access page.";
export const noServerAt = (address: string) => `No KeyConnect server at ${address}`;
export const DEVICE_DENIED = "KeyConnect sign-in was not approved.";
export const DEVICE_EXPIRED = "The KeyConnect code expired. Run /login keyconnect again.";

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * Splits the key pi hands over. A signed-in credential gives `<server>|<key>` (the server is `https://` or
 * `http://`), anything else (pi's generic API key, `$KEYCONNECT_API_KEY`) is a bare key without a server.
 */
export function splitKey(apiKey: string | undefined): { key: string; server?: string } {
  const value = apiKey ?? "";
  const bar = value.indexOf("|");
  if (bar > 0 && /^https?:\/\//.test(value)) return { server: value.slice(0, bar), key: value.slice(bar + 1) };
  return { key: value };
}

/** `https` (or `http` to a loopback host), a trailing `/` or `/v1` removed, any other path refused. */
export function normaliseServer(raw: string): string {
  let url: URL;
  try {
    url = new URL(raw.trim());
  } catch {
    throw new Error("KeyConnect: the server address is not a valid URL. Use https://<server>.");
  }
  const loopback = LOOPBACK.has(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) {
    throw new Error("KeyConnect: the server address must use https (http is only allowed for localhost, 127.0.0.1 and [::1]).");
  }
  if (url.username || url.password || url.search || url.hash || !["/", "/v1", "/v1/"].includes(url.pathname)) {
    throw new Error("KeyConnect: the server address must be the server itself, optionally ending in /v1 (no other path, query or credentials).");
  }
  return url.origin;
}

/** The server address now: `KEYCONNECT_BASE_URL`. Throws the no-server text without one. */
export function resolveServer(env: NodeJS.ProcessEnv = process.env): string {
  const raw = env.KEYCONNECT_BASE_URL?.trim();
  if (!raw) throw new Error(NO_SERVER);
  return normaliseServer(raw);
}

/** Like {@link resolveServer} but undefined instead of throwing (the offline phase never fails). */
export function tryResolveServer(env: NodeJS.ProcessEnv = process.env): string | undefined {
  try {
    return resolveServer(env);
  } catch {
    return undefined;
  }
}
