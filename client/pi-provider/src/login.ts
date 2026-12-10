// `/login keyconnect` -> "KeyConnect" (design D3): server address, key, a check against /v1/models, one credential.
import { getModelList } from "./models.ts";
import { LOGIN_REFUSED, NO_SERVER, noServerAt, normaliseServer } from "./settings.ts";

/** pi's legacy OAuth login callbacks, the part this sign-in uses. */
export type LoginCallbacks = {
  onPrompt(prompt: { message: string; placeholder?: string; allowEmpty?: boolean }): Promise<string>;
  onProgress?(message: string): void;
  signal?: AbortSignal;
};

export type KeyConnectCredential = { access: string; refresh: string; expires: number; server: string };

const HUNDRED_YEARS_MS = 100 * 365 * 24 * 3600 * 1000;

export async function login(callbacks: LoginCallbacks): Promise<KeyConnectCredential> {
  const signal = callbacks.signal ?? new AbortController().signal;
  const answer = (
    await callbacks.onPrompt({ message: "KeyConnect server address", placeholder: "KEYCONNECT_BASE_URL", allowEmpty: true })
  ).trim();
  signal.throwIfAborted();
  const raw = answer || process.env.KEYCONNECT_BASE_URL?.trim();
  if (!raw) throw new Error(NO_SERVER);
  const server = normaliseServer(raw);
  const key = (await callbacks.onPrompt({ message: "KeyConnect API key (from the API access page)" })).trim();
  signal.throwIfAborted();
  if (!key) throw new Error(LOGIN_REFUSED);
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
