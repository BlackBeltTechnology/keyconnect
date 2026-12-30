// `/login keyconnect` -> "KeyConnect" (design D3, group-admins-and-admin-plugin D23): server address, then "Sign in
// with the browser" (device code: the server creates a named API key once the person approves it on <server>/device)
// or "Paste an API key"; a check against /v1/models; one credential. Only pi's login callbacks are used (onPrompt,
// onSelect, onDeviceCode, onProgress, signal): no browser, no listener, no onAuth, so pi's /login, the
// pi-agent-dashboard's package sign-in and a headless terminal run the same steps.
import { hostname } from "node:os";
import { getModelList } from "./models.ts";
import { DEVICE_DENIED, DEVICE_EXPIRED, LOGIN_REFUSED, NO_SERVER, noServerAt, normaliseServer, tryResolveServer } from "./settings.ts";

/** pi's legacy OAuth login callbacks, the part this sign-in uses. */
export type LoginCallbacks = {
  onPrompt(prompt: { message: string; placeholder?: string; allowEmpty?: boolean; type?: "secret" }): Promise<string>;
  onSelect?(prompt: { message: string; options: { id: string; label: string }[] }): Promise<string | undefined>;
  onDeviceCode?(info: { userCode: string; verificationUri: string; intervalSeconds?: number; expiresInSeconds?: number }): void;
  onProgress?(message: string): void;
  signal?: AbortSignal;
};

export type KeyConnectCredential = { access: string; refresh: string; expires: number; server: string };

const HUNDRED_YEARS_MS = 100 * 365 * 24 * 3600 * 1000;
const WAYS = [
  { id: "browser", label: "Sign in with the browser" },
  { id: "key", label: "Paste an API key" },
];

export async function login(callbacks: LoginCallbacks): Promise<KeyConnectCredential> {
  const signal = callbacks.signal ?? new AbortController().signal;
  // hosts have no prefilled value: a known address is shown, and an empty answer takes it
  const known = tryResolveServer();
  const answer = (
    await callbacks.onPrompt({
      message: known ? `KeyConnect server address (leave empty for ${known})` : "KeyConnect server address",
      placeholder: known ?? "https://keyconnect.example.com",
      allowEmpty: known !== undefined,
    })
  ).trim();
  signal.throwIfAborted();
  const raw = answer || process.env.KEYCONNECT_BASE_URL?.trim();
  if (!raw) throw new Error(NO_SERVER);
  const server = normaliseServer(raw);
  // a host without onSelect (an older pi) gets the paste way
  const way = callbacks.onSelect ? await callbacks.onSelect({ message: "How do you want to sign in?", options: WAYS }) : "key";
  signal.throwIfAborted();
  if (way !== "browser" && way !== "key") throw new Error("KeyConnect sign-in cancelled.");
  const key = way === "browser" ? await deviceKey(server, callbacks, signal) : await pastedKey(callbacks, signal);
  let listed: { status: number; data?: unknown[] };
  try {
    listed = await getModelList(server, key, signal);
  } catch {
    signal.throwIfAborted();
    throw new Error(noServerAt(server));
  }
  if (listed.status === 401) throw new Error(LOGIN_REFUSED);
  if (listed.status !== 200 || !listed.data) throw new Error(noServerAt(server));
  callbacks.onProgress?.(`Signed in to KeyConnect at ${server}`);
  return { access: key, refresh: "", expires: Date.now() + HUNDRED_YEARS_MS, server };
}

async function pastedKey(callbacks: LoginCallbacks, signal: AbortSignal): Promise<string> {
  // pi's adapter keeps `type: "secret"`: the pi-agent-dashboard masks the field; pi's terminal shows it as before
  const key = (await callbacks.onPrompt({ type: "secret", message: "KeyConnect API key (from the API access page)" })).trim();
  signal.throwIfAborted();
  if (!key) throw new Error(LOGIN_REFUSED);
  return key;
}

/** This computer's name for the key ("pi on work-laptop"): the host name without its domain. */
function deviceName(): string {
  return (hostname().split(".")[0] || "this computer").slice(0, 64);
}

async function post(server: string, path: string, body: unknown, signal: AbortSignal): Promise<{ status: number; json?: any }> {
  const res = await fetch(`${server}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
    signal,
    redirect: "error",
  });
  try {
    return { status: res.status, json: await res.json() };
  } catch {
    return { status: res.status };
  }
}

/** Resolves after `ms`, or rejects at once when the sign-in is aborted. */
function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason);
    const timer = setTimeout(() => { signal.removeEventListener("abort", stop); resolve(); }, ms);
    const stop = () => { clearTimeout(timer); reject(signal.reason); };
    signal.addEventListener("abort", stop, { once: true });
  });
}

/** Device sign-in: start, show the code and `<server>/device`, poll until the person answers or the code expires. */
async function deviceKey(server: string, callbacks: LoginCallbacks, signal: AbortSignal): Promise<string> {
  let started: { status: number; json?: any };
  try {
    started = await post(server, "/api/device/start", { client: "pi", device: deviceName() }, signal);
  } catch {
    signal.throwIfAborted();
    throw new Error(noServerAt(server));
  }
  const s = started.json;
  if (started.status !== 200 || typeof s?.device_code !== "string" || typeof s?.user_code !== "string") {
    throw new Error(noServerAt(server));
  }
  // only an address on the server the person chose is shown (never another host from the answer)
  const own = typeof s.verification_uri === "string" && s.verification_uri.startsWith(`${server}/`);
  const verificationUri = own ? s.verification_uri : `${server}/device`;
  const interval = Math.max(1, Number(s.interval) || 5);
  const expires = Math.max(1, Number(s.expires_in) || 600);
  callbacks.onDeviceCode?.({ userCode: s.user_code, verificationUri, intervalSeconds: interval, expiresInSeconds: expires });
  const deadline = Date.now() + expires * 1000;
  let wait = interval;
  while (Date.now() < deadline) {
    await sleep(wait * 1000, signal);
    let polled: { status: number; json?: any };
    try {
      polled = await post(server, "/api/device/poll", { device_code: s.device_code }, signal);
    } catch {
      signal.throwIfAborted();
      continue; // a network blip: the code stays valid until it expires
    }
    if (polled.status === 429) { wait = Math.min(wait * 2, 60); continue; }
    const status = polled.json?.status;
    if (status === "approved" && typeof polled.json.api_key === "string") return polled.json.api_key;
    if (status === "denied") throw new Error(DEVICE_DENIED);
    if (status === "expired") throw new Error(DEVICE_EXPIRED);
  }
  throw new Error(DEVICE_EXPIRED);
}
