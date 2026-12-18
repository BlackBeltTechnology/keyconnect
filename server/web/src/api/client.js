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

export async function request(method, path, { params, body, signal, anonymous = false } = {}) {
  const qs = params ? new URLSearchParams(Object.entries(params).filter(([, v]) => v != null)).toString() : "";
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(qs ? `${path}?${qs}` : path, {
    method, headers, signal, credentials: "same-origin", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) { if (!anonymous) signIn(); throw new ApiError(401, null); } // anonymous: the join page signs in itself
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
  /** The join page: the user if signed in, else null (no sign-in redirect). */
  meMaybe: () => request("GET", "/api/web/me", { anonymous: true }).catch((e) => { if (e.status === 401) return null; throw e; }),
  // invitations (web-frontend "Invitations on the home page")
  invites: () => get("/api/web/invites"),
  acceptInvite: (id) => request("POST", `/api/web/invites/${encodeURIComponent(id)}/accept`),
  declineInvite: (id) => request("POST", `/api/web/invites/${encodeURIComponent(id)}/decline`),
  // group admins ("My group"; group-administration)
  group: (signal) => get("/api/web/group", { signal }),
  groupSettings: (body) => request("PUT", "/api/web/group/settings", { body }),
  groupMembers: (signal) => get("/api/web/group/members", { signal }),
  groupLookup: (email) => request("POST", "/api/web/group/lookup", { body: { email } }),
  groupAddPerson: (email) => request("POST", "/api/web/group/people", { body: { email } }),
  groupInvite: (email) => request("POST", "/api/web/group/invites", { body: { email } }),
  groupWithdraw: (id) => request("DELETE", `/api/web/group/invites/${encodeURIComponent(id)}`),
  groupRemove: (userId) => request("DELETE", `/api/web/group/members/${encodeURIComponent(userId)}`),
  groupSharing: (signal) => get("/api/web/group/sharing", { signal }),
  groupAudit: (signal) => get("/api/web/group/audit", { signal }),
  previewOptions: (signal) => get("/api/web/group/preview-options", { signal }),
  preview: (body, signal) => request("POST", "/api/web/group/preview", { body, signal }),
  groupAccounts: (signal) => get("/api/web/group/accounts", { signal }),
  groupProviders: (signal) => get("/api/web/group/providers", { signal }),
  groupConnectKey: (body) => request("POST", "/api/web/group/accounts", { body }),
  groupAccountPatch: (id, body) => request("PATCH", `/api/web/group/accounts/${encodeURIComponent(id)}`, { body }),
  groupAccountDelete: (id) => request("DELETE", `/api/web/group/accounts/${encodeURIComponent(id)}`),
  groupRelogin: (id) => request("POST", `/api/web/group/accounts/${encodeURIComponent(id)}/relogin`),
  groupLoginStart: (body) => request("POST", "/api/web/group/logins", { body }),
  groupLoginStatus: (id) => get(`/api/web/group/logins/${encodeURIComponent(id)}`),
  groupLoginRedirect: (id, redirect_url) => request("POST", `/api/web/group/logins/${encodeURIComponent(id)}/redirect`, { body: { redirect_url } }),
  // invite links (admin side) and the join page
  inviteLinks: (signal) => get("/api/web/invite-links", { signal }),
  createLink: (lifetime, max_uses) => request("POST", "/api/web/invite-links", { body: { lifetime, max_uses } }),
  revokeLink: (id) => request("DELETE", `/api/web/invite-links/${encodeURIComponent(id)}`),
  joinInfo: (token) => request("GET", token ? `/api/web/invite-links/${encodeURIComponent(token)}` : "/api/web/invite-links/held", { anonymous: true }),
  joinHold: (token) => request("POST", `/api/web/invite-links/${encodeURIComponent(token)}/hold`, { anonymous: true }),
  joinAccept: (token) => request("POST", token ? `/api/web/invite-links/${encodeURIComponent(token)}/accept` : "/api/web/invite-links/held/accept"),
};
