// Public join page for an invite link (group-administration "Joining through an invite link", design D17).
// New people are the usual case: "Create account" first, and back from signing up they join without asking again. `/join/<token>`: the token is read once and
// removed from the address bar (kept in memory); a signed-out visitor's link is held server side (`hold`) and the
// sign-in returns to the fixed `/join`. Every invalid link shows one message. No Referer (server header).
import { html, toString } from "../lib/html.js";
import { icon, button, alert } from "../components/ui.js";
import { api, browser, setCsrf } from "../api/client.js";
import { applyStyles } from "../lib/dom.js";

const J = { token: null, info: null, me: null, view: "ask", error: null, busy: false, signedUp: false };
const NEW = "kc-join-new"; // this tab pressed "Create account" (sessionStorage): the join was already asked for
const INVALID = "This invite link is invalid or has expired";

const card = (body) => html`<main class="login-wrap"><div class="login-card stack">
  <div class="row"><span class="brand-mark">${icon("key", "icon-sm")}</span><strong>KeyConnect</strong></div>
  <section class="panel"><div class="panel-body stack">${body}</div></section>
</div></main>`;

function view() {
  const i = J.info;
  if (J.view === "invalid") return card(html`<h1 class="text-xl">${INVALID}</h1><p class="muted">Ask the person who sent it for a new link.</p>`);
  if (J.view === "loading") return card(html`<div class="skeleton sk-line w-40"></div>`);
  if (J.view === "joined") return card(alert({ tone: "ok", title: `You joined ${i.group}`, body: `Opening ${i.group} in KeyConnect.` }));
  const head = html`<h1 class="text-xl">${i.inviter ? `${i.inviter} invited you to the ${i.group} group` : `Join ${i.group}`}</h1><p class="muted">Members of a group share AI subscriptions on KeyConnect.</p>`;
  const err = J.error ? html`<p class="field-error" role="alert">${J.error}</p>` : "";
  if (J.me) {
    if (i.already_member) return card(html`${head}${alert({ tone: "info", title: `You are already in ${i.group}`, body: "Nothing to do here." })}<a class="btn" href="/metrics">Open KeyConnect</a>`);
    return card(html`${head}
      <div class="join-who"><span class="avatar avatar-sm" aria-hidden="true">${J.me.name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase()}</span><div class="cell-main"><span>${J.me.name}</span><small>${J.me.email || ""}</small></div></div>
      ${err}${button({ label: `Join ${i.group}`, variant: "primary", action: "join-accept", disabled: J.busy, attrs: "data-block" })}`);
  }
  return card(html`${head}${err}
    ${button({ label: "Create account", variant: "primary", action: "join-signup", attrs: "data-block" })}
    ${button({ label: "I already have an account", action: "join-signin", attrs: "data-block" })}`);
}

function render() {
  document.title = J.info ? `Join ${J.info.group} · KeyConnect` : "Join · KeyConnect";
  const root = document.getElementById("app");
  root.innerHTML = toString(view());
  applyStyles(root);
}

/** Called by the router for `/join` and `/join/<token>`; renders on its own (no shell, no session needed). */
export async function start() {
  const m = location.pathname.match(/^\/join\/([^/]+)$/);
  if (m) { J.token = decodeURIComponent(m[1]); history.replaceState(null, "", "/join"); }
  J.view = "loading"; J.error = null; J.busy = false; render();
  try {
    const [me, info] = await Promise.all([api.meMaybe(), api.joinInfo(J.token)]);
    J.me = me; J.info = info; J.view = "ask";
    if (me) {
      setCsrf(me.csrf_token);
      J.signedUp = !!sessionStorage.getItem(NEW) && info.has_home === false; sessionStorage.removeItem(NEW);
      if (J.signedUp && !info.already_member) return await accept();
    }
  } catch {
    J.view = "invalid";
  }
  render();
}

async function accept() {
  J.busy = true; render();
  try {
    await api.joinAccept(J.token);
    J.view = "joined"; render();
    browser.go(J.signedUp ? "/download?welcome" : "/metrics"); // a new person's next step is the desktop app
  } catch (e) {
    J.busy = false;
    if (e.status === 404) J.view = "invalid";
    else J.error = e.status && e.status < 500 ? e.message : "That did not work. Try again.";
    render();
  }
}

async function signIn(which) {
  try {
    const r = J.token ? await api.joinHold(J.token) : { login: "/api/web/auth/login?return_to=/join", signup: "/api/web/auth/login?return_to=/join&create=1" };
    if (which === "signup") sessionStorage.setItem(NEW, "1"); else sessionStorage.removeItem(NEW);
    browser.go(which === "signup" ? r.signup : r.login);
  } catch { J.view = "invalid"; render(); }
}

export const actions = {
  "join-signin": () => signIn("signin"),
  "join-signup": () => signIn("signup"),
  "join-accept": accept,
};
export const isJoin = (p) => p === "/join" || p.startsWith("/join/");
