// API client: the only place the web client talks to keyconnect-api, always under /api/web/* (browser class:
// session cookie, X-CSRF-Token on changes). A 401 anywhere sends the browser to sign in through Keycloak.
export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error?.message || `HTTP ${status}`);
    this.status = status;
    this.code = body?.error?.type || null;
  }
}

let csrf = null;
export const setCsrf = (token) => { csrf = token; };

/** Full-page redirect to Keycloak's login page through the BFF; returns here afterwards. Once per page load:
 * parallel 401s (me + the page's data) must not start a second navigation that aborts the first. */
export const signIn = () => {
  if (browser.leaving) return;
  browser.leaving = true;
  browser.go(`/api/web/auth/login?return_to=${encodeURIComponent(location.pathname + location.search)}`);
};
/** Full-page navigation (indirection so tests can observe it; jsdom cannot navigate). */
export const browser = { leaving: false, go: (url) => location.assign(url) };

export async function request(method, path, { params, body, signal } = {}) {
  const qs = params ? new URLSearchParams(Object.entries(params).filter(([, v]) => v != null)).toString() : "";
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(qs ? `${path}?${qs}` : path, {
    method, headers, signal, credentials: "same-origin", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) { signIn(); throw new ApiError(401, null); }
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
  return res.status === 204 ? null : res.json();
}

const get = (path, opts) => request("GET", path, opts);

export const api = {
  me: () => get("/api/web/me"),
  devices: () => get("/api/web/devices"),
  revokeDevice: (id) => request("DELETE", `/api/web/devices/${encodeURIComponent(id)}`),
  access: () => get("/api/web/access"),
  keys: () => get("/api/web/keys"),
  createKey: (name) => request("POST", "/api/web/keys", { body: { name } }),
  revokeKey: (id) => request("DELETE", `/api/web/keys/${encodeURIComponent(id)}`),
  /** Device sign-in approval: the typed code goes only in the body (never the address). */
  deviceLookup: (code) => request("POST", "/api/web/device/lookup", { body: { user_code: code } }),
  deviceApprove: (code) => request("POST", "/api/web/device/approve", { body: { user_code: code } }),
  deviceDeny: (code) => request("POST", "/api/web/device/deny", { body: { user_code: code } }),
  downloads: () => get("/api/web/downloads"),
  /** tab: overview|cost|performance|reliability|accounts|people; query: {scope, range, group_id} */
  kpi: (tab, query, signal) => get(`/api/web/kpi/${tab}`, { params: query, signal }),
  modelInsight: (signal) => get("/api/web/kpi/model-insight", { signal }),
  logout: () => request("POST", "/api/web/auth/logout"),
};
