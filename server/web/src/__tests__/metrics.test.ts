// L1: metrics header, tabs, states and races over the KPI API (spec web-frontend, usage-kpis).
import { expect, test } from "vitest";
import { open, text, click, byText, settle, until, drawn, header, sortBy, openFilter, filterPopup, typeInto, names, slowFetch } from "./harness";

const scopes = () => [...document.querySelectorAll('[data-action="metrics-scope"]')].map((b) => b.textContent?.trim());
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const cardValue = (label: string) => [...document.querySelectorAll(".stat-label")].find((e) => e.firstChild?.textContent === label)?.parentElement?.querySelector(".stat-value");
const NOTHING = { requests: 0, input: 0, output: 0, cache_read: 0, cost: 0 };
const emptyUsage = () => ({ status: 200, body: { meta: { scope: "me", range: "24h", bucket_s: 60, start: "", end: "", no_group: false },
  totals: { ...NOTHING, ttft_p50_ms: null, success_rate: null }, previous: { ...NOTHING, ttft_p50_ms: null }, sources: Object.fromEntries(["own", "gift", "spare"].map((k) => [k, { requests: 0, input: 0, output: 0, cache_read: 0, cost: 0 }])), hours: null, series: {}, models: [] } });

// First in the file: the Usage island keeps its numbers from one test to the next, and only its first load can show the error.
test.each([["/metrics", "usage", "Cached input"], ["/metrics/accounts", "accounts", "Value this month"]])("X403 %s: error state with retry, then data", async (path, tab, shown) => {
  let fail = true;
  await open(path, { [tab]: () => (fail ? { status: 500, body: { error: { type: "keyconnect_internal" } } } : undefined) });
  expect(text()).toMatch(/Could not load/);
  expect(byText("button", "Try again")).not.toBeNull();
  fail = false;
  // undefined from the override falls back to the fixture
  await click(byText("button", "Try again"));
  await until(() => text().includes(shown));
  expect(text()).toContain(shown);
});

test("member header: Me and My group (platform), note, range and Refresh, no external metrics button", async () => {
  const mock = await open("/metrics");
  expect(document.querySelector("h1")?.textContent).toBe("Usage");
  expect(scopes()).toEqual(["Me", "My group (platform)"]);
  expect(text()).toContain("You can see only platform.");
  expect([...document.querySelectorAll('[data-action="range"]')].map((b) => b.textContent)).toEqual(["1h", "24h", "7d", "30d"]);
  expect(document.querySelector('[data-action="refresh"]')).not.toBeNull();
  expect(text()).not.toMatch(/Open full metrics/);
  expect(mock.state.calls).toContain("GET /api/web/kpi/usage?scope=me&range=24h");
  for (const label of ["Requests", "Tokens", "Cost", "Cached input", "Cost over time", "Token types", "Whose tokens", "Models"]) expect(text()).toContain(label);
  expect(cardValue("Requests")?.textContent).toMatch(/\d/);
  expect(byText("tbody tr", /claude-sonnet-4-5/)).not.toBeNull();
  expect(text()).not.toContain("Busiest times"); // hours only for 7d and 30d
});

test("admin: All groups adds a Group filter with every group and sends group_id", async () => {
  const mock = await open("/metrics", { me: { is_admin: true } });
  expect(scopes()).toEqual(["Me", "My group (platform)", "All groups"]);
  expect(text()).toContain("Admins can see every group.");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  const sel = document.getElementById("m-group") as HTMLSelectElement;
  expect([...sel.options].map((o) => o.text)).toEqual(["All groups", "platform", "data"]);
  sel.value = "g-data";
  sel.dispatchEvent(new Event("change", { bubbles: true }));
  await settle(); await settle();
  await until(() => mock.state.calls.includes("GET /api/web/kpi/usage?scope=all&range=24h&group_id=g-data"));
  expect(mock.state.calls).toContain("GET /api/web/kpi/usage?scope=all&range=24h&group_id=g-data");
});

test("E427 admin without a group: Me shows You have no group, All groups shows data", async () => {
  await open("/metrics", { me: { is_admin: true, group: null, group_state: "none" } });
  expect(text()).toContain("You have no group");
  expect(text()).not.toContain("Cached input");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  await until(() => text().includes("Cached input"));
  expect(text()).not.toContain("You have no group");
  expect(text()).toContain("Cached input");
});

test("E4013 admin without a home group: My group shows the invite notice, All groups works", async () => {
  await open("/metrics", { me: { is_admin: true, group: null, group_state: "many" } });
  await click(byText('[data-action="metrics-scope"]', "My group"));
  expect(text()).toContain("You need an invite to join KeyConnect");
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  await until(() => text().includes("Cached input"));
  expect(text()).toContain("Cached input");
});

test("People has no Me: a member sees the group at once without a scope row, and Usage keeps Me", async () => {
  const mock = await open("/metrics");
  await click(byText("a.nav-link", "People"));
  expect(mock.state.calls).toContain("GET /api/web/kpi/people?scope=group&range=24h");
  expect(mock.state.calls.some((c) => c.startsWith("GET /api/web/kpi/people?scope=me"))).toBe(false);
  expect(scopes()).toEqual([]);
  expect(text()).not.toContain("Switch to your group");
  expect(text()).toContain("Ben Ortiz");
  expect(text()).toContain("Ana Lima (you)");
  await click(byText("a.nav-link", "Usage"));
  expect(document.querySelector('[data-action="metrics-scope"][aria-pressed="true"]')?.textContent?.trim()).toBe("Me");
});

test("People for an admin offers My group and All groups only", async () => {
  await open("/metrics/people", { me: { is_admin: true } });
  expect(scopes()).toEqual(["My group (platform)", "All groups"]);
});

test("E430 empty range on Usage: No requests in this time range, Show last 30 days sets 30d without looping", async () => {
  const mock = await open("/metrics", { usage: emptyUsage });
  await click(byText('[data-action="range"]', "1h"));
  await until(() => text().includes("No requests in this time range"));
  expect(text()).toContain("No requests in this time range");
  await click(byText("button", "Show last 30 days"));
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("30d");
  expect(text()).toContain("No requests in this time range");
  const calls = mock.state.calls.length;
  await wait(20);
  expect(mock.state.calls.length).toBe(calls);
});

test("E430 empty range on a tab drawn from the page data: Show last 30 days", async () => {
  const none = (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 60, start: "", end: "", no_group: false }, accounts: [] } });
  await open("/metrics/accounts", { accounts: none });
  await click(byText("button", "Show last 30 days"));
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("30d");
  expect(text()).toContain("No requests in this time range");
});

test("F405 a late 30d answer does not overwrite the 24h numbers", async () => {
  await open("/metrics");
  const before = cardValue("Requests")?.textContent;
  slowFetch("range=30d", 60);
  (document.querySelector('[data-action="range"][data-value="30d"]') as HTMLElement).click();
  (document.querySelector('[data-action="range"][data-value="24h"]') as HTMLElement).click();
  await wait(120);
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("24h");
  expect(cardValue("Requests")?.textContent).toBe(before);
});

// web-frontend "New numbers replace old ones in place"
const byRange = (rows: (n: number) => unknown[]) => (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 3600, start: "", end: "", no_group: false },
  people: rows(({ "24h": 1, "7d": 7, "30d": 30 } as Record<string, number>)[q.range] ?? 1) } });
const person = (id: string, name: string, n: number, cost: number) => ({ person: { user_id: id, name }, requests: n, tokens: n * 1000, cost_usd: cost * n, own_accounts: 1, used_from_others_pct: 0, signed_in: true, last_sign_in: "2027-03-01T10:00:00Z" });
const rangedPeople = byRange((k) => [person("u-ana", "Ana Lima", 100 * k, 1), person("u-ben", "Ben Ortiz", 200 * k, 2), person("u-chen", "Chen Wu", 50 * k, 0.5)]);

test("another range keeps the sort and the same row nodes, with no loading placeholder", async () => {
  await open("/metrics/people", { people: rangedPeople });
  await sortBy("Cost");
  expect(names()).toEqual(["Ben Ortiz", "Ana Lima (you)", "Chen Wu"]);
  const rows = [...document.querySelectorAll("tbody tr")];
  slowFetch("range=7d", 30);
  (document.querySelector('[data-action="range"][data-value="7d"]') as HTMLElement).click();
  expect(document.querySelector(".skeleton")).toBeNull();
  expect([...document.querySelectorAll("tbody tr")]).toEqual(rows); // the old numbers stay meanwhile
  await until(() => rows[0].textContent!.includes("1,400"));
  expect([...document.querySelectorAll("tbody tr")]).toEqual(rows);
  expect(rows[0].textContent).toContain("1,400");
  expect(header("Cost").getAttribute("aria-sort")).toBe("descending");
  expect(document.querySelector(".skeleton")).toBeNull();
});

test("two quick range changes end with the last one, whichever answer comes last", async () => {
  await open("/metrics/people", { people: rangedPeople });
  slowFetch("range=7d", 60);
  (document.querySelector('[data-action="range"][data-value="7d"]') as HTMLElement).click();
  (document.querySelector('[data-action="range"][data-value="30d"]') as HTMLElement).click();
  await wait(120);
  await drawn();
  expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("30d");
  expect(text()).toContain("6,000"); // Ben: 200 x 30
  expect(text()).not.toContain("1,400"); // 7d
});

// web-frontend "Every table sorts and filters by column"
test("People: sort by Cost, Requests from 400, 2 of 5 shown, Clear filters", async () => {
  await open("/metrics/people");
  await sortBy("Cost");
  await openFilter("Requests");
  await typeInto("Requests from", "400");
  expect(names()).toEqual(["Ben Ortiz", "Ana Lima (you)"]);
  expect(text()).toContain("2 of 5 shown");
  await click(byText("button", "Clear filters"));
  expect(names()).toHaveLength(5);
  expect(text()).not.toContain("of 5 shown");
  expect(header("Cost").getAttribute("aria-sort")).toBe("descending"); // clearing filters keeps the sort
});

test("People: numbers as people type them, 10k for Tokens", async () => {
  await open("/metrics/people", { people: peopleOf([person("u-ana", "Ana Lima", 8, 1), person("u-ben", "Ben Ortiz", 12, 1)]) });
  await openFilter("Tokens");
  expect(filterPopup()).not.toBeNull();
  await typeInto("Tokens from", "10k");
  expect(names()).toEqual(["Ben Ortiz"]);
  expect(text()).toContain("1 of 2 shown");
});

test("E426 Performance: room on the caller's accounts", async () => {
  await open("/metrics/performance");
  const row = (m: string) => byText("tbody tr", new RegExp(`^${m.split("/")[1]}`))!.textContent!;
  expect(row("anthropic/claude-sonnet-4-5")).toContain("Ana's Claude Max: 30%");
  expect(row("anthropic/claude-sonnet-4-5")).toContain("Ben's Claude Pro: 15%");
  expect(row("kimi/k2")).toContain("No account");
});

const calls = (mock: { state: { calls: string[] } }, tab: string) => mock.state.calls.filter((c) => c.startsWith(`GET /api/web/kpi/${tab}?`)).at(-1);
const graph = (title: string) => document.querySelector(`[role="img"][aria-label^="${title}, by model"]`)?.getAttribute("aria-label") ?? "";

const seg = (group: string, name: string) => click(byText(`[data-island="performance"] [aria-label="${group}"] button`, name));
const chartNames = () => [...document.querySelectorAll('main [data-slot="chart"]')].map((c) => c.getAttribute("aria-label")?.split(":")[0]);
const boxes = () => [...document.querySelectorAll('[data-island="performance"] table [role="checkbox"]')];
const reliability = (failover_count: number | null) => (q: Record<string, string>) => ({ status: 200, body: { meta: { scope: q.scope, range: q.range, bucket_s: 900, start: "", end: "", no_group: false },
  success_rate: 0.98, errors: 4, failover_count, sticky_rate: 0.9, accounts_in_cooldown: 0, errors_over_time: [] } });

test("Performance compares the models in three graphs with a model selector and the attribution", async () => {
  await open("/metrics/performance");
  expect(graph("Speed")).toContain("claude-haiku-4-5 145, 410 ms");
  expect(graph("Smart or fast")).toContain("gpt-5.1 68, 2.31 s");
  expect(graph("Smart or cheap")).toContain("claude-haiku-4-5 55, $5.00");
  expect(graph("Smart or cheap")).not.toContain("deepseek-chat"); // Artificial Analysis has nothing on it
  expect(document.querySelector('section[aria-label="Compare models"] [data-slot="multi-select"]')?.textContent).toBe("All models");
  expect(byText("a", "Data from Artificial Analysis")?.getAttribute("href")).toBe("https://artificialanalysis.ai");
});

test("Performance: the cards and the switch choose the chart, per model, typical and slowest, or errors by cause", async () => {
  await open("/metrics/performance");
  expect(chartNames()[0]).toBe("Whole answer over time, by model");
  await seg("Show", "Output speed");
  expect(chartNames()[0]).toBe("Output speed over time, by model");
  await click(byText("button[aria-pressed]", /^First token.*slowest 5%/));
  await seg("Split by", "Typical and slowest");
  expect(chartNames()[0]).toBe("First token over time, all models");
  await click(byText("button[aria-pressed]", /^Success rate/));
  expect(chartNames()[0]).toBe("Errors over time, by cause");
  expect(text()).toContain("Provider overloaded");
});

test("Performance: two ticks in the table compare those two, and the others stay to tick", async () => {
  const mock = await open("/metrics/performance");
  const all = boxes().length;
  await click(boxes().find((b) => b.textContent === "gpt-5.1") ?? null);
  await click(boxes().find((b) => b.textContent === "claude-haiku-4-5") ?? null);
  expect(calls(mock, "performance")).toContain("models=openai%2Fgpt-5.1%2Canthropic%2Fclaude-haiku-4-5");
  await until(() => !graph("Speed").includes("claude-sonnet"));
  expect(graph("Speed").match(/;/g)).toHaveLength(1); // two models
  expect(document.querySelector('section[aria-label="Compare models"] [data-slot="multi-select"]')?.textContent).toBe("2 models");
  expect(boxes()).toHaveLength(all);
});

test("Performance without Artificial Analysis data shows only our own measurements", async () => {
  await open("/metrics/performance", { "model-insight": { fetched_at: null, attribution: "Data from Artificial Analysis", attribution_url: "https://artificialanalysis.ai", models: [] } });
  expect(graph("Speed")).not.toBe("");
  expect(graph("Smart or cheap")).toBe("");
  expect(text()).not.toContain("Artificial Analysis");
});

test("Performance hides the failover count when retry is off", async () => {
  await open("/metrics/performance", { reliability: reliability(null) });
  expect(text()).toContain("Success rate");
  expect(text()).toContain("98.0%");
  expect(text()).not.toMatch(/failed over|saved by another account/i);
});

test("Performance shows success rate, errors with the saved ones, and the account kept", async () => {
  await open("/metrics/performance", { reliability: reliability(3) });
  for (const label of ["Success rate", "4 errors, 3 saved by another account", "Kept on the same account"]) expect(text()).toContain(label);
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
const openPeople = (overrides = {}) => open("/metrics/people", overrides);
const personRow = (name: string) => byText("tbody tr", new RegExp(name)) as HTMLElement;
const cell = (row: HTMLElement, label: string) => row.querySelector(`td[data-label="${label}"]`)?.textContent?.trim();

test("People lists every member: without requests it says so under the name, with dashes instead of zeros", async () => {
  await openPeople();
  const dara = personRow("Dara Kim");
  expect(dara.querySelector("small")?.textContent).toBe("No requests in this range");
  expect(["Requests", "Tokens", "Cost", "From others"].map((l) => cell(dara, l))).toEqual(["-", "-", "-", "-"]);
  expect(cell(dara, "Own accounts")).toBe("1");
  expect(dara.textContent).not.toContain("Not signed in yet");
  expect(personRow("Ben Ortiz").textContent).not.toContain("No requests in this range");
  expect(text()).not.toContain("No requests in this time range");
});

test("People marks a member who never signed in with Not signed in yet under the name", async () => {
  await openPeople();
  const bob = personRow("Bob Test");
  expect(bob.querySelector("small")?.textContent).toBe("Not signed in yet");
  expect(cell(bob, "Requests")).toBe("-");
  expect(personRow("Ana Lima").querySelector("small")).toBeNull();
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

test("every metrics tab draws its graphs with the one shared chart (plugin/ui/chart.jsx)", async () => {
  for (const [path, names] of Object.entries({ "/metrics": ["Cost over time, by model"], "/metrics/accounts": [], "/metrics/people": [],
    "/metrics/performance": ["Whole answer over time, by model", "Speed, by model", "Smart or fast, by model", "Smart or cheap, by model", "Kept on the same account over time"] })) {
    await open(path, { me: { is_admin: true } });
    expect(chartNames(), path).toEqual(names);
    expect(document.querySelectorAll("main canvas"), path).toHaveLength(0);
  }
});

test("Performance with one bucket of data still draws, with no data says Not enough data yet", async () => {
  const pt = (v: number | null, i: number) => ({ t: new Date(Date.UTC(2026, 10, 20, 12) + i * 900e3).toISOString(), v, p95: v, partial: false });
  const model = "anthropic/claude-haiku-4-5";
  const perf = (vals: (number | null)[]) => ({ meta: { scope: "group", range: "24h", bucket_s: 900, start: "", end: "", no_group: false },
    latency_p50_ms: 3350, latency_p95_ms: 5260, ttft_p50_ms: 2580, ttft_p95_ms: 4070, output_speed_p50_tps: 96,
    latency_over_time: vals.map(pt), ttft_over_time: vals.map(pt), by_model: Object.fromEntries(["latency", "ttft", "speed"].map((k) => [k, { [model]: vals.map(pt) }])),
    models: [{ model, ttft_p50_ms: 2580, ttft_p95_ms: 4070, latency_p50_ms: 3350, output_speed_p50_tps: 96, room: [] }] });
  await open("/metrics/performance", { performance: perf([null, null, 3350, null]) });
  expect(chartNames()).toContain("Whole answer over time, by model");
  expect(text()).not.toContain("Not enough data yet");
  await open("/metrics/performance", { performance: perf([null, null, null]) });
  expect(chartNames()).not.toContain("Whole answer over time, by model");
  expect(text()).toContain("Not enough data yet");
  expect(text()).toContain("3.35 s"); // the cards still show
});

test.each([[true, "all"], [false, "group"]])("?scope=all of the plugin's Usage link (admin: %s) opens with scope %s, also on the next tab", async (is_admin, scope) => {
  const mock = await open("/metrics?scope=all", { me: { is_admin } });
  expect(document.querySelector('[data-action="metrics-scope"][aria-pressed="true"]')?.getAttribute("data-value")).toBe(scope);
  expect(mock.state.calls).toContain(`GET /api/web/kpi/usage?scope=${scope}&range=24h`);
  expect(mock.state.calls.some((c: string) => c.includes("/kpi/usage?scope=me"))).toBe(false);
  await click(document.querySelector('a[href="/metrics/performance"]'));
  expect(mock.state.calls).toContain(`GET /api/web/kpi/performance?scope=${scope}&range=24h`);
  expect(mock.state.calls).toContain(`GET /api/web/kpi/reliability?scope=${scope}&range=24h`);
});

const tick = (name: string) => click([...document.querySelectorAll('table [role="checkbox"]')].find((b) => b.textContent === name) ?? null);
const picks = () => [...document.querySelectorAll('[data-slot="multi-select"]')].map((b) => b.textContent);

test("models are ticked one after another, stay on the next page and clear again", async () => {
  const mock = await open("/metrics");
  await until(() => !!byText('table [role="checkbox"]', "claude-sonnet-4-5"));
  await tick("claude-sonnet-4-5");
  await tick("gpt-5.1");
  expect(calls(mock, "usage")).toContain("models=anthropic%2Fclaude-sonnet-4-5%2Copenai%2Fgpt-5.1");
  expect(picks()).toEqual(["2 models"]); // scope Me: no People filter
  expect(document.querySelectorAll('table [role="checkbox"]').length).toBeGreaterThan(2); // the others can still be ticked
  await click(document.querySelector('a[href="/metrics/performance"]'));
  expect(calls(mock, "performance")).toContain("models=anthropic");
  expect(calls(mock, "reliability")).toContain("models=anthropic");
  expect(location.search).toContain("models=anthropic/claude-sonnet-4-5,openai/gpt-5.1");
  await click(byText("button", "Clear"));
  expect(calls(mock, "performance")).not.toContain("models=");
  expect(location.search).toBe("");
});

test("People filter from the address: only that person; nothing matching offers Clear filters", async () => {
  const mock = await open("/metrics/people?people=u-ben");
  expect(calls(mock, "people")).toContain("people=u-ben");
  expect(document.querySelectorAll("tbody tr")).toHaveLength(1);
  await open("/metrics?models=kimi/k9", { usage: emptyUsage });
  expect(text()).toContain("Nothing matches these filters");
  await click(byText("button", "Clear filters"));
  expect(location.search).toBe("");
});

// A2: a copied address shows the recipient the same page
const PAGES = [["/metrics", "usage"], ["/metrics/performance", "performance"], ["/metrics/accounts", "accounts"], ["/metrics/people", "people"]];
test("scope, group and time range are in the address of every metrics page, and a fresh load of it asks for the same", async () => {
  let mock = await open("/metrics", { me: { is_admin: true } });
  await click(byText('[data-action="metrics-scope"]', "All groups"));
  const sel = document.getElementById("m-group") as HTMLSelectElement;
  sel.value = "g-data"; sel.dispatchEvent(new Event("change", { bubbles: true }));
  await settle(); await settle();
  await click(byText('[data-action="range"]', "7d"));
  for (const [path] of PAGES) {
    await click(document.querySelector(`a.nav-link[href="${path}"]`));
    expect(location.pathname + location.search).toBe(`${path}?scope=all&group=g-data&range=7d`);
  }
  for (const [path, tab] of PAGES) {
    mock = await open(`${path}?scope=all&group=g-data&range=7d`, { me: { is_admin: true } });
    expect(calls(mock, tab)).toBe(`GET /api/web/kpi/${tab}?scope=all&range=7d&group_id=g-data`);
    expect(document.querySelector('[data-action="range"][aria-pressed="true"]')?.textContent).toBe("7d");
    expect((document.getElementById("m-group") as HTMLSelectElement).value).toBe("g-data");
    expect(location.search).toBe("?scope=all&group=g-data&range=7d");
  }
  await click(document.querySelector('a.nav-link[href="/download"]'));
  expect(location.search).toBe("");
});

test.each(PAGES)("a member who opens an admin's link to %s gets their own group, without the people they can't see", async (path, tab) => {
  const mock = await open(`${path}?scope=all&group=g-data&range=7d&people=u-stranger,u-ben`);
  expect(calls(mock, tab)).toBe(`GET /api/web/kpi/${tab}?scope=group&range=7d&people=u-ben`);
  expect(mock.state.calls.some((c) => c.includes("scope=all") || c.includes("g-data"))).toBe(false);
  expect(location.search).toBe("?scope=group&range=7d&people=u-ben");
  await open(`${path}?scope=all&people=u-stranger`);
  expect(text()).not.toContain("Nothing matches these filters");
  expect(location.search).toBe("?scope=group");
});

test("a link to a group that is gone shows all groups", async () => {
  const mock = await open("/metrics?scope=all&group=g-gone", { me: { is_admin: true } });
  expect(mock.state.calls.some((c) => c.includes("g-gone"))).toBe(false);
  expect(location.search).toBe("?scope=all");
});

// A6: "Whose tokens" adds up to the total, whatever source the requests carry
const whose = () => Object.fromEntries([...document.querySelectorAll('section[aria-label="Whose tokens"] dl > div')].map((d) => [d.querySelector("dt")!.textContent, d.querySelector("dd")!.textContent]));
test("Whose tokens: shared providers and refusals have a row, an unknown source is Everything else", async () => {
  const sum = (requests: number, cost: number) => ({ requests, input: requests, output: 0, cache_read: 0, cost });
  const usage = (sources: object) => (q: Record<string, string>) => ({ status: 200, body: { ...emptyUsage().body, meta: { ...emptyUsage().body.meta, scope: q.scope }, totals: sum(10, 124), models: [{ model: "openai/gpt-5.1", ...sum(10, 124), estimate: false }],
    series: { "openai/gpt-5.1": [{ t: "2027-03-01T10:00:00Z", ...sum(10, 124) }] }, sources: { own: sum(0, 0), gift: sum(0, 0), spare: sum(0, 0), ...sources } } });
  await open("/metrics", { usage: usage({ shared: sum(7, 100), none: sum(1, 0), later: sum(2, 24) }) });
  expect(whose()).toEqual({ "Own accounts": "$0.00", Gifts: "$0.00", "Group's spare tokens": "$0.00", "Shared with all groups": "$100.00", "Refused, nobody's": "$0.00", "Everything else": "$24.00" });
  await click(byText('[aria-label="Show"] button', "Requests"));
  expect(whose()).toMatchObject({ "Shared with all groups": "7", "Refused, nobody's": "1", "Everything else": "2" });
  await open("/metrics", { usage: usage({ own: sum(10, 124) }) });
  expect(Object.keys(whose())).toEqual(["Own accounts", "Gifts", "Group's spare tokens"]);
});

test("the Usage chart switches between cost, tokens and requests", async () => {
  await open("/metrics");
  expect(text()).toContain("Cost over time");
  await click(byText('[aria-label="Show"] button', "Tokens"));
  expect(text()).toContain("Tokens over time");
  await click(byText('[aria-label="Show"] button', "Requests"));
  expect(text()).toContain("Requests over time");
});
