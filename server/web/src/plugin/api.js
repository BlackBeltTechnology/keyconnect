// Plugin API client: the only place the plugin talks to keyconnect-api, always under /kc-plugin/api/* on the LiteLLM
// admin host (plugin route class: gate session + plugin session cookie + X-CSRF-Token on writes). The CSRF token lives
// in this module's memory only, never in storage or the DOM (design D8).
export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error?.message || `HTTP ${status}`);
    this.status = status;
    this.code = body?.error?.type || null;
    this.extra = body?.error || {};
  }
}

const BASE = "/kc-plugin/api";
let csrf = null;
let onLost = () => {};
/** Called when the plugin session is gone (401 that is not a re-sign-in request): the page asks LiteLLM again. */
export const onSessionLost = (fn) => { onLost = fn; };

export async function request(method, path, { params, body } = {}) {
  const qs = params ? new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "")).toString() : "";
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(`${BASE}${path}${qs ? `?${qs}` : ""}`, {
    method, headers, credentials: "same-origin", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const err = new ApiError(res.status, data);
    if (res.status === 401 && !err.extra.sign_in_url) onLost(err);
    throw err;
  }
  return data;
}

const get = (path, params) => request("GET", path, { params });
const send = (method, path, body) => request(method, path, { body });
const enc = encodeURIComponent;

export const api = {
  /** Exchange LiteLLM's claim; keeps the CSRF token in memory. */
  async auth(claim) {
    const me = await send("POST", "/plugin-auth", { session_claim: claim });
    csrf = me.csrf;
    return me;
  },
  me: () => get("/me"),
  groups: () => get("/groups"),
  createGroup: (name, makeHome = false) => send("POST", "/groups", { name, make_home: makeHome }),
  renameGroup: (id, name) => send("PATCH", `/groups/${enc(id)}`, { name }),
  groupImpact: (id) => get(`/groups/${enc(id)}/impact`),
  deleteGroup: (id) => send("DELETE", `/groups/${enc(id)}`),
  previewRules: (id, rules) => send("POST", `/groups/${enc(id)}/rules/preview`, { rules }),
  saveRules: (id, rules, token) => send("PUT", `/groups/${enc(id)}/rules`, { rules, token }),
  resetOrder: (id, token) => send("POST", `/groups/${enc(id)}/order/reset`, { token }),
  appoint: (id, userId) => send("POST", `/groups/${enc(id)}/admins`, { user_id: userId }),
  unappoint: (id, userId) => send("DELETE", `/groups/${enc(id)}/admins/${enc(userId)}`),
  links: (id) => get(`/groups/${enc(id)}/links`),
  createLink: (id, lifetime, maxUses) => send("POST", `/groups/${enc(id)}/links`, { lifetime, max_uses: maxUses }),
  revokeLink: (linkId) => send("DELETE", `/links/${enc(linkId)}`),
  inviteMax: () => get("/invite-link-max"),
  setInviteMax: (days) => send("PUT", "/invite-link-max", { days }),
  people: () => get("/people"),
  person: (id) => get(`/people/${enc(id)}`),
  homeImpact: (id, home) => get(`/people/${enc(id)}/impact`, { home }),
  setHome: (id, groupId) => send("PUT", `/people/${enc(id)}/home`, { group_id: groupId }),
  addAsk: (id, groupId) => send("POST", `/people/${enc(id)}/ask`, { group_id: groupId }),
  removeAsk: (id, groupId) => send("DELETE", `/people/${enc(id)}/ask/${enc(groupId)}`),
  grant: (id, role) => send("POST", `/people/${enc(id)}/roles`, { role }),
  revokeRole: (id, role) => send("DELETE", `/people/${enc(id)}/roles/${enc(role)}`),
  suspend: (id) => send("POST", `/people/${enc(id)}/suspend`),
  restore: (id) => send("POST", `/people/${enc(id)}/restore`),
  revokeKeys: (id) => send("POST", `/people/${enc(id)}/revoke-keys`),
  pauseAccounts: (id) => send("POST", `/people/${enc(id)}/pause-accounts`),
  addPerson: (body) => send("POST", "/people", body),
  removePasskeys: (id) => send("POST", `/people/${enc(id)}/remove-passkeys`),
  tempPassword: (id) => send("POST", `/people/${enc(id)}/temporary-password`),
  accounts: () => get("/accounts"),
  pause: (id) => send("POST", `/accounts/${enc(id)}/pause`),
  resume: (id) => send("POST", `/accounts/${enc(id)}/resume`),
  disconnect: (id) => send("DELETE", `/accounts/${enc(id)}`),
  pauseProvider: (id) => send("POST", `/providers/${enc(id)}/pause`),
  resumeProvider: (id) => send("POST", `/providers/${enc(id)}/resume`),
  gifts: () => get("/gifts"),
  endGift: (id) => send("POST", `/gifts/${enc(id)}/end`),
  catalogue: () => get("/providers/catalogue"),
  addShared: (body) => send("POST", "/accounts/shared", body),
  startShared: (body) => send("POST", "/accounts/shared/logins", body),
  relogin: (id) => send("POST", `/accounts/${enc(id)}/relogin`),
  sharedLogin: (loginId) => get(`/accounts/shared/logins/${enc(loginId)}`),
  sharedRedirect: (loginId, url) => send("POST", `/accounts/shared/logins/${enc(loginId)}/redirect`, { redirect_url: url }),
  cancelShared: (loginId) => send("DELETE", `/accounts/shared/logins/${enc(loginId)}`),
  setCaps: (id, caps) => send("PUT", `/accounts/${enc(id)}/caps`, { caps }),
  keys: () => get("/keys"),
  revokeKey: (id) => send("POST", `/keys/${enc(id)}/revoke`),
  models: () => get("/models"),
  setShortName: (name, target) => send("PUT", `/short-names/${enc(name)}`, { target }),
  removeShortName: (name) => send("DELETE", `/short-names/${enc(name)}`),
  setModelSettings: (id, body) => send("PUT", `/model-settings/${id.split("/").map(enc).join("/")}`, body),
  clearModelSettings: (id, was) => send("DELETE", `/model-settings/${id.split("/").map(enc).join("/")}`, { was }),
  setRouteSettings: (id, body) => send("PUT", `/route-settings/${enc(id)}`, body),
  clearRouteSettings: (id, was) => send("DELETE", `/route-settings/${enc(id)}`, { was }),
  requests: () => get("/requests"),
  health: () => get("/health"),
  audit: (params) => get("/audit", params),
};
