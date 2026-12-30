// Public join page for an invite link (group-administration "Joining through an invite link", design D17).
// The token is read once, kept server-side for the sign-in round trip, and removed from the address bar. Group names
// render as text (html escapes). Mock states: signed in, signed out, new person (signs up on Keycloak's page and comes
// back; KeyConnect creates no account), and an invalid link.
import { html } from "./lib/html.js";
import { icon, button, alert, segmented } from "./components/ui.js";
import { mount, render, toast, themeButton } from "./kit.js";

const S = { who: "signedIn", step: "ask" };
if (location.pathname.includes("/join/")) history.replaceState(null, "", location.pathname.replace(/\/join\/[^/]+$/, "/join"));

const card = (body) => html`<div class="login-wrap"><div class="login-card stack">
  <div class="row"><span class="brand-mark">${icon("key", "icon-sm")}</span><strong>KeyConnect</strong><span class="ml-auto">${themeButton()}</span></div>
  <section class="panel"><div class="panel-body stack">${body}</div></section>
  <div class="demo-bar mock-float row" tabindex="0" role="group" aria-label="Mock views"><span class="faint text-xs">Mock: view as</span>${segmented([{ id: "signedIn", label: "Signed in" }, { id: "signedOut", label: "Signed out" }, { id: "new", label: "New person" }, { id: "bad", label: "Bad link" }], S.who, "who", "View as")}</div>
</div></div>`;

const invite = html`<h1 class="text-xl">Ana Kovacs invited you to the platform group</h1><p class="muted">Members of a group share AI subscriptions on KeyConnect.</p>`;

function view() {
  if (S.who === "bad") return card(html`<h1 class="text-xl">This invite link is invalid or has expired</h1><p class="muted">Ask the person who sent it for a new link.</p>`);
  if (S.step === "joined") return card(alert({ tone: "ok", title: "You joined platform", body: "Opening platform in KeyConnect." }));
  if (S.who === "signedIn") return card(html`${invite}
    <div class="join-who"><span class="avatar avatar-sm" aria-hidden="true">LR</span><div class="cell-main"><span>Lea Roth</span><small>lea.roth@northwind.dev</small></div><button type="button" class="link-btn" data-action="inert">Not you? Sign out</button></div>
    ${button({ label: "Join platform", variant: "primary", action: "join", attrs: 'data-block' })}`);
  if (S.who === "signedOut") return card(html`${invite}
    ${button({ label: "Sign in to join", icon: "login", variant: "primary", action: "signIn", attrs: 'data-block' })}
    <p class="muted text-sm">Sign in with your passkey or password. You come back here to confirm.</p>
    ${button({ label: "I don't have an account", variant: "ghost", action: "toNew" })}`);
  return card(html`${invite}
    ${button({ label: "Create an account", variant: "primary", action: "signUp", attrs: 'data-block' })}
    <p class="muted text-sm">You sign up on the KeyConnect sign-in page with your work email, confirm it, and come back here to join. Use a passkey (Touch ID, Windows Hello or your password manager): no password, no codes.</p>
    ${button({ label: "I already have an account", variant: "ghost", action: "toOut" })}`);
}

mount(view, {
  who: (el) => { S.who = el.dataset.value; S.step = "ask"; render(); },
  join: () => { S.step = "joined"; render(); },
  signIn: () => { S.who = "signedIn"; render(); toast("Signed in with your passkey."); },
  toNew: () => { S.who = "new"; render(); },
  signUp: () => { S.who = "signedIn"; render(); toast("Account created and email confirmed. You're back on the invite."); },
  toOut: () => { S.who = "signedOut"; render(); },
  inert: () => toast("Not part of this mock.", "info"),
});
