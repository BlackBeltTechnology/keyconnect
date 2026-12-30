// Desktop world model (docs/testing/scenario-model.md): the factors a user's popover depends on, their levels
// (equivalence classes plus boundary values), the constraints between them, and the concretizer that turns one
// abstract row into fake /api/app/* data plus the outcome the specs predict for it (the oracle).
import type { Fx } from "../fake";
import { pairwise, type Forbidden, type Row } from "./pairwise";

export const FACTORS = {
  team: ["one", "ask_only"], // home group only / home group plus an ask-only group
  own: ["0", "1", "4"], // own accounts: none, one, more than the top 3
  ownState: ["active", "needs_login", "paused", "unknown"], // state of the first own account
  plan: ["subscription_window", "metered", "unlimited"],
  left: ["none", "0", "14", "15", "16", "100"], // % left of the first own account; running low at <= 15
  received: ["none", "active", "almost_gone"], // a gift received, almost gone at >= 90% used
  askable: ["0", "2", "7"], // accounts I can ask for: none, some, more than the top 3
  outOpen: ["0", "4", "5"], // my open asks; Ask is disabled at 5
  incoming: ["0", "ok", "no_room", "usd"], // an ask waiting for me
  spare: ["0", "1", "5"], // accounts in the group's spare tokens
  names: ["short", "long"], // short names / the longest names and non-ASCII
  look: ["mac", "win", "gnome"],
} as const;
export type World = Row<typeof FACTORS>;

const not = (f: string, l: string, g: string, levels: readonly string[]) => levels.map((m) => [f, l, g, m] as const);
export const FORBIDDEN: Forbidden[] = [
  // No own account: its state, plan and level don't exist; the generator keeps the defaults only.
  ...not("own", "0", "ownState", ["needs_login", "paused", "unknown"]),
  ...not("own", "0", "plan", ["metered", "unlimited"]),
  ...not("own", "0", "left", ["none", "0", "14", "15", "16"]),
  // Unlimited plans and unknown usage have no reading.
  ...not("plan", "unlimited", "left", ["0", "14", "15", "16", "100"]),
  ...not("ownState", "unknown", "left", ["0", "14", "15", "16", "100"]),
  ...not("plan", "unlimited", "ownState", ["unknown"]),
  // An incoming ask is for my first account: none without one, none on a plan without gifts, dollars only on metered.
  ...not("own", "0", "incoming", ["ok", "no_room", "usd"]),
  ...not("plan", "unlimited", "incoming", ["ok", "no_room", "usd"]),
  ...not("incoming", "usd", "plan", ["subscription_window"]),
  ...not("incoming", "ok", "plan", ["metered"]),
  ...not("incoming", "no_room", "plan", ["metered"]),
];

export const SEED = 20261130;
export const ROWS = pairwise(FACTORS, FORBIDDEN, SEED);

const person = (name: string) => ({ user_id: `u-${name.split(" ")[0].toLowerCase()}`, name });
const reset = () => new Date(Date.now() + 3 * 3600e3).toISOString();
const LONG = {
  account: "Claude Max for the platform team (EU)", // 37 of 40 characters allowed
  owner: "Maximilian-Alexander von Hohenzollern-Sigmaringen",
  asker: "Zoë Ångström-Łukasiewicz",
  group: "platform-engineering-and-developer-experience",
  other: "data-science-and-machine-learning-research",
};

export type Expect = {
  noTeam: string | null;
  noAccounts: boolean; // "No accounts yet."
  startButtons: boolean; // "Ask for tokens" + "Connect account" on Accounts
  chain: boolean; // "Your queue" card
  spareText: string | null; // "<N> accounts" in the queue
  low: string | null; // running low banner
  ownBadge: string | null; // first own account's badge or sub line
  relogin: boolean; // first own account needs sign-in: "Sign in again" on the closed row, last known usage kept (9.11)
  receivedDanger: boolean;
  asksCount: string | null;
  fiveAsks: boolean;
  seeAll: string | null;
  nobody: boolean;
  askOnlySection: string | null;
  noRoom: boolean;
  usdGive: boolean;
};

export function concretize(w: World): { fx: Fx; expect: Expect; look: { look: string; translucent: boolean } } {
  const long = w.names === "long";
  const groupName = long ? LONG.group : "platform";
  const otherGroup = long ? LONG.other : "design";
  const n = Number(w.own);
  const leftPct = w.left === "none" ? null : Number(w.left);
  const accounts = Array.from({ length: n }, (_, i) => {
    const label = i === 0 && long ? LONG.account : ["Claude Max", "GLM Coding Plan", "ChatGPT Pro", "Gemini"][i];
    const first = i === 0;
    const plan = first ? w.plan : "subscription_window";
    const state = first ? w.ownState : "active";
    const lp = first ? leftPct : 65;
    const known = state !== "unknown";
    const windows = plan === "unlimited" || (first && lp === null && known) ? [] : [{ window: "week", used_pct: known ? 100 - (lp ?? 0) : null, reset_at: reset(), known }];
    return {
      id: `a${i + 1}`, label, provider: "claude", provider_name: "Claude", plan, status: state === "needs_login" ? "needs_login" : "active",
      paused_by: state === "paused" ? "admin" : null, windows, left_pct: known ? lp : null,
      sharing_enabled: state === "unknown" || i === 1, limit_pct: 60, leftovers_enabled: false, limit_min_pct: 10, limit_max_pct: 80,
      weekly_budget_usd: plan === "metered" ? 200 : null, plan_name: null, fee_usd: null, fee_by_owner: false,
      provider_email: long ? "maximilian.alexander.hohenzollern@platform-engineering.example.com" : null, gifts_given: [],
    };
  });
  const giver = person(long ? LONG.owner : "Ana Silva");
  const received = w.received === "none" ? [] : [{
    gift_id: "g1", account_id: "x1", account_label: long ? LONG.account : "Copilot", provider_name: "Claude", giver, receiver: person("Ben Miller"),
    amount: "10", unit: "pct", window_label: "week", status: "active", left_pct: w.received === "almost_gone" ? 0.5 : 8,
    used_pct: w.received === "almost_gone" ? 9.5 : 2, reset_at: reset(), ends_at: null,
  }];
  const owners = long ? [LONG.owner, "Kenji Watanabe", "Priya Raman", "Tomás Herrera", "Mei Chen", "Olga Petrova", "Bob Stone"]
    : ["Kenji Watanabe", "Priya Raman", "Tomás Herrera", "Mei Chen", "Olga Petrova", "Bob Stone", "Ana Silva"];
  const k = Number(w.askable);
  const askable = Array.from({ length: k }, (_, i) => {
    const askOnly = w.team === "ask_only" && i % 2 === 1;
    const reason = k === 7 && i === 5 ? "Paused by an admin" : k === 7 && i === 6 ? "Needs sign-in" : null;
    return { account_id: `k${i + 1}`, label: i === 0 && long ? LONG.account : `${owners[i].split(" ")[0]} Claude`, provider_name: "Claude",
      owner: person(owners[i]), unit: "pct", window_label: "week", max_amount: "50", can_ask: reason === null, reason,
      left_pct: reason ? 0 : 60 - i * 7, group_name: askOnly ? otherGroup : null, ask_only: askOnly };
  });
  const outgoing = Array.from({ length: Number(w.outOpen) }, (_, i) => ({
    ask_id: `o${i + 1}`, account_id: `x${i + 10}`, account_label: `Other ${i + 1}`, provider_name: "Claude", asker: person("Ben Miller"), owner: person(owners[i]),
    amount: "10", unit: "pct", duration: "1w", window_label: "week", message: i === 0 && long ? "Need this to finish the quarterly migration of every pipeline before Friday." : null,
    status: "open", created_at: new Date(Date.now() - (i + 1) * 3600e3).toISOString(), max_give: null, room_ok: null,
  }));
  const incoming = w.incoming === "0" ? [] : [{
    ask_id: "r1", account_id: "a1", account_label: accounts[0]?.label ?? "Claude Max", provider_name: "Claude", asker: person(long ? LONG.asker : "Priya Raman"),
    owner: person("Ben Miller"), amount: w.incoming === "usd" ? "20" : "10", unit: w.incoming === "usd" ? "usd" : "pct", duration: "1w", window_label: "week",
    message: long ? "Could I borrow some for the long-running evaluation suite this week?" : null, status: "open",
    created_at: new Date(Date.now() - 600e3).toISOString(), max_give: w.incoming === "usd" ? "40" : "50", room_ok: w.incoming !== "no_room",
  }];
  const s = Number(w.spare);
  const spare = Array.from({ length: s }, (_, i) => ({ account_id: `s${i + 1}`, label: i === 0 && long ? LONG.account : `${owners[6 - i].split(" ")[0]} Claude`,
    provider_name: "Claude", owner: person(owners[6 - i]), left_pct: s === 5 && i === 3 ? null : s === 5 && i === 4 ? null : 40 - i * 5, needs_sign_in: s === 5 && i === 4 }));
  const items = [...accounts.map((a) => ({ kind: "own", account_id: a.id })), ...received.map((g) => ({ kind: "gift", gift_id: g.gift_id })), { kind: "spare" }];
  const lowOn = n > 0 && w.ownState === "active" && leftPct !== null && leftPct <= 15 && w.plan !== "unlimited";
  const low = lowOn ? { kind: leftPct === 0 ? "out" : "low", left_pct: leftPct, window: "week", window_label: "week", reset_ms: Date.now() + 3 * 3600e3 } : null;
  const fx: Fx = {
    me: { user_id: "u-ben", name: long ? LONG.owner : "Ben Miller", email: long ? "maximilian.alexander.hohenzollern@platform-engineering.example.com" : "ben@example.com",
      group: { id: "g1", name: groupName }, group_state: "one",
      notifications: { asks: true, answers: true, login_expiry: true, gift_almost_gone: false, running_low: true } },
    accounts, gifts: { received, given: [] }, queue: { items, spare, low }, askable, asks: { incoming, outgoing }, writes: [], reads: [],
  };
  const hasAny = n > 0 || received.length > 0;
  const expect: Expect = {
    noTeam: null,
    noAccounts: !hasAny && s === 0,
    startButtons: !hasAny,
    chain: hasAny || s > 0,
    spareText: hasAny || s > 0 ? `${s} ${s === 1 ? "account" : "accounts"}` : null,
    low: low && low.kind === "low" ? `${leftPct}% left this week` : null,
    relogin: n > 0 && w.ownState === "needs_login",
    ownBadge: n === 0 ? null : { needs_login: "Signed out", paused: "Paused by an admin", unknown: "Usage unknown, shared use paused", active: null }[w.ownState],
    receivedDanger: w.received === "almost_gone",
    asksCount: incoming.length ? "1" : null,
    fiveAsks: w.outOpen === "5",
    seeAll: k > 3 ? `See all ${k}` : null,
    nobody: k === 0,
    askOnlySection: w.team === "ask_only" && k > 1 ? `${otherGroup} · ask only` : null,
    noRoom: w.incoming === "no_room",
    usdGive: w.incoming === "usd",
  };
  return { fx, expect, look: { look: w.look, translucent: w.look !== "gnome" } };
}

/** The two worlds outside the pairwise space: no home team. Nothing but the notice renders, no group route is read. */
export function noTeamWorld(state: "many" | "none"): { fx: Fx; text: string } {
  const { fx } = concretize(ROWS[0]);
  fx.me = { ...fx.me, group: null, group_state: state };
  return { fx, text: state === "many" ? "You're in more than one team" : "You're not in a team" };
}

/* ---------- keep-server-on-sign-in / desktop-remember-servers: the sign-in, account and server screens (separate model:
 they replace the popover) ---------- */
export const SETUP_FACTORS = {
  session: ["first_run", "first_run_server", "signed_out", "other_server", "add_account"],
  accounts: ["none", "one", "two_servers", "two_people"], // remembered accounts (person on a server)
  local: ["found", "none"], // a KeyConnect answers at https://kc.localhost:8443 with a trusted certificate
  link: ["none", "confirm"], // an "Open in app" link waits for confirmation
  names: ["short", "long"],
  look: ["mac", "win", "gnome"],
} as const;
export type SetupWorld = Row<typeof SETUP_FACTORS>;
export const SETUP_FORBIDDEN: Forbidden[] = [
  // The probe runs only on a first run with no server; a pending link exists only before a server is set or while signed out.
  ...not("local", "found", "session", ["first_run_server", "signed_out", "other_server", "add_account"]),
  ...not("link", "confirm", "session", ["first_run_server", "other_server", "add_account"]),
  ["local", "found", "link", "confirm"],
  // A first run has no account; "Other server" on the signed-out screen shows only with nothing remembered; Add account
  // needs an account in use.
  ...not("accounts", "one", "session", ["first_run", "first_run_server", "other_server"]),
  ...not("accounts", "two_servers", "session", ["first_run", "first_run_server", "other_server"]),
  ...not("accounts", "two_people", "session", ["first_run", "first_run_server", "other_server"]),
  ["accounts", "none", "session", "add_account"],
  ["accounts", "one", "link", "confirm"],
  ["accounts", "two_servers", "link", "confirm"],
  ["accounts", "two_people", "link", "confirm"],
  ["accounts", "one", "local", "found"],
  ["accounts", "two_servers", "local", "found"],
  ["accounts", "two_people", "local", "found"],
];
export const SETUP_ROWS = pairwise(SETUP_FACTORS, SETUP_FORBIDDEN, SEED);

export type SetupExpect = { a1: boolean; again: boolean; rows: number; wizardSignIn: boolean; linkText: string | null; other: boolean; add: boolean };
export function concretizeSetup(w: SetupWorld) {
  const long = w.names === "long";
  const host = long ? "keyconnect.platform-engineering-and-developer-experience.example.com" : "kc.localhost";
  const server = `https://${host}${long ? "" : ":8443"}`;
  const { fx } = concretize(ROWS[0]);
  if (long) fx.me = { ...fx.me, name: LONG.owner, email: "maximilian.alexander.hohenzollern@platform-engineering.example.com" };
  const pending = w.link === "confirm" ? { kind: "confirm", host, text: `Connect to ${host}?`, accounts: [] } : null;
  const inUse = w.session === "add_account";
  const me = { id: "me", name: fx.me.name, host, active: inUse, ended: false };
  const accounts = {
    none: [],
    one: [me],
    two_servers: [me, { id: "b", name: fx.me.name, host: "keyconnect.example.com", active: false, ended: false }],
    two_people: [me, { id: "p", name: "Priya Raman", host, active: false, ended: true }],
  }[w.accounts];
  const base = { host, footer: "signed_out", footer_text: "Signed out", notices: [], pending_link: pending, accounts };
  const status = {
    first_run: { ...base, setup: true, signed_in: false, onboarded: false, server: null },
    first_run_server: { ...base, setup: true, signed_in: false, onboarded: false, server },
    signed_out: { ...base, setup: true, signed_in: false, onboarded: true, server },
    other_server: { ...base, setup: true, signed_in: false, onboarded: true, server },
    add_account: { ...base, setup: false, signed_in: true, onboarded: true, server, footer: "connected", footer_text: `Connected · ${host}` },
  }[w.session];
  const again = (w.session === "signed_out" || w.session === "other_server") && w.link === "none";
  const expect: SetupExpect = {
    a1: w.session === "first_run" && w.local === "found" && w.link === "none",
    again,
    rows: again ? accounts.length : 0,
    wizardSignIn: w.session === "first_run_server",
    linkText: w.link === "confirm" ? `Connect to ${host}?` : null,
    other: w.session === "other_server",
    add: inUse,
  };
  return { fx, status, server, host, rows: accounts.length, local: w.local === "found" ? "https://kc.localhost:8443" : null, expect, look: { look: w.look, translucent: w.look !== "gnome" } };
}
