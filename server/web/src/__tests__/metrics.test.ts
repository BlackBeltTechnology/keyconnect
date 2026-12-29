// L1: metrics header, tabs, states and races over the KPI API (spec web-frontend, usage-kpis).
import { expect, test } from "vitest";
import { open, text, click, byText, settle } from "./harness";

const scopes = () => [...document.querySelectorAll('[data-action="metrics-scope"]')].map((b) => b.textContent?.trim());
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("member header: Me and My group (platform), note, range and Refresh, no external metrics button", async () => {
  const mock = await open("/metrics");
  expect(scopes()).toEqual(["Me", "My group (platform)"]);
  expect(text()).toContain("You can see only platform.");
  expect([...document.querySelectorAll('[data-action="range"]')].map((b) => b.textContent)).toEqual(["1h", "24h", "7d", "30d"]);
  expect(document.querySelector('[data-action="refresh"]')).not.toBeNull();
  expect(text()).not.toMatch(/Open full metrics/);
  expect(mock.state.calls).toContain("GET /api/web/kpi/overview?scope=me&range=24h");
  for (const label of ["Requests", "Tokens", "Cost at list price", "Time to first token, p50", "Top models"]) expect(text()).toContain(label);
  expect(text()).toContain("1,906");
});

test("admin: All groups adds a Group filter with every group and sends group_id", async () => {
  const mock = await open("/metrics/cost", { me: { is_admin: true } });
  expect(scopes()).toEqual(["Me", "My group (platform)", "All groups"]);
  expect(text()).toContain("Admins can see every group.");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  const sel = document.getElementById("m-group") as HTMLSelectElement;
  expect([...sel.options].map((o) => o.text)).toEqual(["All groups", "platform", "data"]);
  sel.value = "g-data";
  sel.dispatchEvent(new Event("change", { bubbles: true }));
  await settle();
  expect(mock.state.calls).toContain("GET /api/web/kpi/cost?scope=all&range=24h&group_id=g-data");
});

test("E427 admin without a group: Me shows You have no group, All groups shows data", async () => {
  await open("/metrics", { me: { is_admin: true, group: null, group_state: "none" } });
  expect(text()).toContain("You have no group");
  expect(text()).not.toContain("1,906");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  expect(text()).not.toContain("You have no group");
  expect(text()).toContain("1,906");
});

test("E4013 admin without a home group: My group shows the invite notice, All groups works", async () => {
  await open("/metrics", { me: { is_admin: true, group: null, group_state: "many" } });
  await click(byText('[data-action="metrics-scope"]', "My group"));
  expect(text()).toContain("You need an invite to join KeyConnect");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  expect(text()).toContain("1,906");
});

test("People with scope Me asks to switch; Show my group switches the scope", async () => {
  const mock = await open("/metrics/people");
  expect(text()).toContain("Switch to your group");
  expect(mock.state.calls.some((c) => c.startsWith("GET /api/web/kpi/people"))).toBe(false);
  await click(byText("button", "Show my group"));
  expect(mock.state.calls).toContain("GET /api/web/kpi/people?scope=group&range=24h");
  expect(text()).toContain("Ben Ortiz");
  expect(text()).toContain("Ana Lima (you)");
});

test("E430 empty range: Show last 30 days sets 30d and shows the empty state again without looping", async () => {
  const emptyOverview = (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 60, start: "", end: "", no_group: false },
    requests: 0, success_rate: null, total_tokens: 0, cache_share: null, cost_usd: 0, cost_change_pct: null, ttft_p50_ms: null, ttft_p95_ms: null,
    requests_over_time: [], cost_over_time: [], top_models: [], top_people: null } });
  const mock = await open("/metrics", { overview: emptyOverview });
  await click(byText('[data-action="range"]', "1h"));
  expect(text()).toContain("No requests in this time range");
  await click(byText("button", "Show last 30 days"));
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("30d");
  expect(text()).toContain("No requests in this time range");
  await wait(20);
  expect(mock.state.calls.filter((c) => c.startsWith("GET /api/web/kpi/overview")).length).toBe(3);
});

test("X403 error state with retry, then data", async () => {
  let fail = true;
  await open("/metrics/cost", { cost: (q: Record<string, string>) => (fail ? { status: 500, body: { error: { type: "keyconnect_internal" } } } : undefined) });
  expect(text()).toContain("Could not load this view");
  fail = false;
  // undefined from the override falls back to the fixture
  await click(byText("button", "Try again"));
  expect(text()).toContain("Cost by provider");
});

test("F405 a late 30d answer does not overwrite the 24h panels", async () => {
  const mock = await open("/metrics");
  const slow = mock.handle;
  mock.handle = (m: string, u: string, b: unknown) => (u.includes("range=30d") ? wait(60).then(() => slow(m, u, b)) : slow(m, u, b));
  (document.querySelector('[data-action="range"][data-value="30d"]') as HTMLElement).click();
  (document.querySelector('[data-action="range"][data-value="24h"]') as HTMLElement).click();
  await wait(120);
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("24h");
  expect(text()).toContain("Last 24h");
});

test("E426 Performance: insight with attribution and room on the caller's accounts; unmatched model shows no insight", async () => {
  await open("/metrics/performance");
  const row = (m: string) => byText("tbody tr", new RegExp(`^${m}`))!.textContent!;
  expect(row("anthropic/claude-sonnet-4-5")).toMatch(/Intelligence index 63/);
  expect(row("anthropic/claude-sonnet-4-5")).toContain("$3.00 / $15.00 per 1M tokens");
  expect(row("anthropic/claude-sonnet-4-5")).toContain("Ana's Claude Max: 30%");
  expect(row("anthropic/claude-sonnet-4-5")).toContain("Ben's Claude Pro: 15%");
  expect(row("kimi/k2")).toContain("No data");
  expect(byText("a", "Data from Artificial Analysis")?.getAttribute("href")).toBe("https://artificialanalysis.ai");
});

test("Reliability hides the failover count when retry is off", async () => {
  await open("/metrics/reliability", { reliability: (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 900, start: "", end: "", no_group: false },
    success_rate: 0.98, errors: 4, failover_count: null, sticky_rate: 0.9, accounts_in_cooldown: 0, errors_over_time: [] } }) });
  expect(text()).toContain("Success rate");
  expect(text()).not.toMatch(/failed over/i);
});

test("Accounts: split bar labels, Value this month with fee line only when a fee is set", async () => {
  await open("/metrics/accounts");
  const row = (l: string) => byText("tbody tr", new RegExp(`^${l}`))!.textContent!.replace(/\s+/g, " ");
  expect(row("Ana's Claude Max")).toContain("Outside KeyConnect 8%");
  expect(row("Ana's Claude Max")).toContain("for $200.00 fee");
  expect(row("Team OpenAI key")).toContain("$96.10");
  expect(row("Team OpenAI key")).not.toContain("fee");
  // the account name is the title, the provider and the owner under it (subscription-accounts "Account names")
  expect(row("Ana's Claude Max")).toContain("Claude · Ana Lima");
});

const peopleOf = (rows: unknown[]) => (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 3600, start: "", end: "", no_group: false }, people: rows } });
const openPeople = async (overrides = {}) => {
  const mock = await open("/metrics/people", overrides);
  await click(byText("button", "Show my group"));
  return mock;
};
const personRow = (name: string) => byText("tbody tr", new RegExp(name)) as HTMLElement;

test("People lists every member: zero usage reads No requests in this range (muted), not a row of zeros", async () => {
  await openPeople();
  const dara = personRow("Dara Kim");
  expect(dara.textContent).toContain("No requests in this range");
  expect(dara.querySelector(".muted")?.textContent).toBe("No requests in this range");
  expect(dara.textContent).not.toMatch(/\$0\.00|0%/);
  expect(dara.textContent).not.toContain("Not signed in yet");
  expect(personRow("Ben Ortiz").textContent).not.toContain("No requests in this range");
  expect(text()).not.toContain("No requests in this time range");
});

test("People marks a member who never signed in with a Not signed in yet chip", async () => {
  await openPeople();
  const bob = personRow("Bob Test");
  expect(bob.querySelector(".badge")?.textContent).toBe("Not signed in yet");
  expect(bob.textContent).toContain("No requests in this range");
  expect(personRow("Ana Lima").querySelector(".badge")).toBeNull();
});

test("People with members but no requests shows the table, not the empty state", async () => {
  await openPeople({ people: peopleOf([
    { person: { user_id: "u-ana", name: "Ana Lima" }, requests: 0, tokens: 0, cost_usd: 0, own_accounts: 0, used_from_others_pct: 0, signed_in: true, last_sign_in: "2027-03-01T10:00:00Z" },
    { person: { user_id: "u-bob", name: "Bob Test" }, requests: 0, tokens: 0, cost_usd: 0, own_accounts: 0, used_from_others_pct: 0, signed_in: false, last_sign_in: null },
  ]) });
  expect(document.querySelectorAll("tbody tr").length).toBe(2);
  expect(text()).not.toContain("No requests in this time range");
});

test("People empty state only when the group has no members", async () => {
  await openPeople({ people: peopleOf([]) });
  expect(text()).toContain("No one in this group yet");
  expect(text()).not.toContain("No requests in this time range");
  expect(document.querySelector("tbody")).toBeNull();
});

test("every metrics tab draws its time series through the shared chart helper (one style, no ad-hoc charts)", async () => {
  const { pendingCharts } = await import("../lib/charts.js");
  const expected: Record<string, string[]> = {
    "/metrics": ["Requests and cost"], "/metrics/cost": ["Tokens by model"], "/metrics/performance": ["Latency", "Time to first token"],
    "/metrics/reliability": ["Errors by class", "Sticky routing"], "/metrics/accounts": [], "/metrics/people": [],
  };
  for (const [path, titles] of Object.entries(expected)) {
    await open(path, { me: { is_admin: true } });
    if (path === "/metrics/people") await click(byText('[data-action="metrics-scope"]', /My group/));
    const charts = [...document.querySelectorAll("[data-kc-chart]")];
    const titled = charts.map((c) => c.closest(".panel")?.querySelector(".panel-title, h2, h3")?.textContent?.trim());
    expect(titled, path).toEqual(titles);
    // every chart element is registered by chart() (mounted by mountCharts), no other canvas/svg plots
    expect(charts.map((c) => c.id).sort(), path).toEqual(pendingCharts().sort());
    expect(document.querySelectorAll("main canvas, main svg.chart"), path).toHaveLength(0);
  }
});

test("Performance with one bucket of data still draws, with no data says Not enough data yet", async () => {
  const pt = (v: number | null, i: number) => ({ t: new Date(Date.UTC(2026, 10, 20, 12) + i * 900e3).toISOString(), v, p95: v, partial: false });
  const perf = (vals: (number | null)[]) => ({ meta: { scope: "group", range: "24h", bucket_s: 900, start: "", end: "", no_group: false },
    latency_p50_ms: 3350, latency_p95_ms: 5260, ttft_p50_ms: 2580, ttft_p95_ms: 4070, output_speed_p50_tps: 96,
    latency_over_time: vals.map(pt), ttft_over_time: vals.map(pt),
    models: [{ model: "anthropic/claude-haiku-4-5", ttft_p50_ms: 2580, ttft_p95_ms: 4070, latency_p50_ms: 3350, output_speed_p50_tps: 96, room: [] }] });
  await open("/metrics/performance", { performance: perf([null, null, 3350, null]) });
  expect(document.querySelectorAll('[data-kc-chart="line"]')).toHaveLength(2);
  expect(text()).not.toContain("Not enough data yet");
  await open("/metrics/performance", { performance: perf([null, null, null]) });
  expect(document.querySelectorAll('[data-kc-chart="empty"]')).toHaveLength(2);
  expect(text()).toContain("Not enough data yet");
  expect(text()).toContain("3.35"); // stat cards still show
});

test.each([[true, "all"], [false, "group"]])("?scope=all of the plugin's Usage link (admin: %s) opens with scope %s, also on the next tab", async (is_admin, scope) => {
  const mock = await open("/metrics?scope=all", { me: { is_admin } });
  expect(document.querySelector('[data-action="metrics-scope"][aria-pressed="true"]')?.getAttribute("data-value")).toBe(scope);
  expect(mock.state.calls).toContain(`GET /api/web/kpi/overview?scope=${scope}&range=24h`);
  expect(mock.state.calls.some((c: string) => c.includes("/kpi/overview?scope=me"))).toBe(false);
  await click(document.querySelector('a[href="/metrics/cost"]'));
  expect(mock.state.calls).toContain(`GET /api/web/kpi/cost?scope=${scope}&range=24h`);
});
