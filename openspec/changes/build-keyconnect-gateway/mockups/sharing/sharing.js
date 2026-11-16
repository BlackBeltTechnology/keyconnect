// Interactive explainer: sharing policies on one quota window, and round-robin vs sticky routing.
// Plain ES module, no dependencies. All numbers are a toy model (percent of one window).

const $ = (s) => document.querySelector(s);
const N = 120; // steps per window
const W = 720, H = 320, Y0 = 300, YS = 2.7; // chart geometry: y(p) = Y0 - p * YS
const y = (p) => Y0 - Math.min(105, p) * YS;
const x = (t) => (t / (N - 1)) * W;

/* ---------------- theme ---------------- */
const THEMES = ["dark", "light", "contrast"];
let theme = localStorage.getItem("kc-share-theme") || "dark";
const applyTheme = () => { document.documentElement.dataset.theme = theme; $("#theme").textContent = `Theme: ${theme === "contrast" ? "high contrast" : theme}`; };
$("#theme").addEventListener("click", () => { theme = THEMES[(THEMES.indexOf(theme) + 1) % 3]; localStorage.setItem("kc-share-theme", theme); applyTheme(); });
applyTheme();

/* ---------------- window simulation ---------------- */
const FIELDS = [
  { group: "Policy", id: "policy", label: "Sharing policy", type: "select", options: [["static", "Static slice (today)"], ["ceiling", "Ceiling with taper"], ["surplus", "Surplus before reset"], ["both", "Ceiling + surplus"]] },
  { group: "Policy", id: "slice", label: "Slice for the group", unit: "%", min: 0, max: 100, step: 5, show: ["static"], hint: "Fixed, handed out by request" },
  { group: "Policy", id: "ceiling", label: "Ceiling", unit: "%", min: 10, max: 100, step: 5, show: ["ceiling", "both"], hint: "Others stop at this much window used" },
  { group: "Policy", id: "taper", label: "Taper starts at", unit: "%", min: 0, max: 100, step: 5, show: ["ceiling", "both"], hint: "Others slow down from here" },
  { group: "Policy", id: "forecast", label: "Forecast the owner from", type: "select", show: ["surplus", "both"], options: [["usual", "Usual window (median)"], ["busy", "Busy window (1.5 × usual)"], ["max", "Maximum pace (3 × usual)"]] },
  { group: "Policy", id: "margin", label: "Safety margin", unit: "%", min: 0, max: 100, step: 5, show: ["surplus", "both"], hint: "Added on top of the forecast" },
  { group: "Owner", id: "history", label: "Owner's usual use per window", unit: "%", min: 5, max: 100, step: 5, hint: "Learned from past windows" },
  { group: "Owner", id: "owner", label: "Owner's real use this window", unit: "%", min: 0, max: 120, step: 5, hint: "Can differ from usual" },
  { group: "Owner", id: "pattern", label: "When the owner works", type: "select", options: [["steady", "Steady, daily rhythm"], ["late", "Mostly near the reset"], ["early", "Mostly early"]] },
  { group: "Group", id: "demand", label: "Group demand", unit: "%", min: 0, max: 200, step: 10, hint: "What others would use if allowed" },
  { group: "Group", id: "people", label: "Active people", unit: "", min: 1, max: 10, step: 1, hint: "Headroom is split equally" },
  { group: "Window", id: "win", label: "Window", type: "select", options: [["week", "Weekly"], ["5h", "5-hour"]] },
];
const PRESETS = [
  { id: "static", label: "Static slice", v: { policy: "static", slice: 20, owner: 30, history: 30, demand: 90, pattern: "steady" } },
  { id: "ceiling", label: "Ceiling 60 / taper 40", v: { policy: "ceiling", ceiling: 60, taper: 40, owner: 30, history: 30, demand: 90, pattern: "steady" } },
  { id: "surplus", label: "Light owner: share surplus", v: { policy: "surplus", forecast: "usual", margin: 25, owner: 25, history: 25, demand: 140, pattern: "steady" } },
  { id: "surprise", label: "Owner busier than usual", v: { policy: "surplus", forecast: "usual", margin: 10, owner: 75, history: 30, demand: 140, pattern: "late" } },
  { id: "both", label: "Recommended", v: { policy: "both", ceiling: 60, taper: 40, forecast: "max", margin: 25, owner: 45, history: 30, demand: 140, pattern: "late" } },
];
const p = { policy: "both", slice: 20, ceiling: 60, taper: 40, forecast: "busy", margin: 25, history: 30, owner: 30, pattern: "steady", demand: 120, people: 4, win: "week" };
let preset = "both"; Object.assign(p, PRESETS.find((x) => x.id === preset).v);

const rnd = (seed) => () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
function weights(kind, cycles, seed) {
  const r = rnd(seed); const w = [];
  for (let t = 0; t < N; t++) {
    const day = 0.55 + 0.45 * Math.max(0, Math.sin((2 * Math.PI * cycles * t) / N - 0.6));
    const shape = kind === "late" ? 0.25 + (1.75 * t) / N : kind === "early" ? 2 - (1.75 * t) / N : 1;
    w.push(day * shape * (0.7 + 0.6 * r()));
  }
  const s = w.reduce((a, b) => a + b, 0); return w.map((v) => v / s);
}

function simulate() {
  const cycles = p.win === "week" ? 7 : 3;
  const wo = weights(p.pattern, cycles, 11), wg = weights("steady", cycles, 29);
  const rate = { usual: p.history, busy: p.history * 1.5, max: Math.min(100, p.history * 3) }[p.forecast] / 100;
  const C = p.ceiling, T = Math.min(p.taper, C - 1);
  let used = 0, own = 0, oth = 0, ownerShort = 0;
  const S = [];
  for (let t = 0; t < N; t++) {
    const o = p.owner * wo[t]; const so = Math.min(o, 100 - used); ownerShort += o - so; used += so; own += so;
    const d = p.demand * wg[t]; const left = 100 - used;
    const factor = used < T ? 1 : used < C ? (C - used) / (C - T) : 0;
    const ceilHead = Math.max(0, C - used);
    const forecast = rate * ((N - t) / N) * 100 * (1 + p.margin / 100);
    const surplus = Math.max(0, left - forecast);
    let avail, gate;
    if (p.policy === "static") { avail = Math.max(0, p.slice - oth); gate = avail > 0 ? "open" : "closed"; }
    else {
      const cAvail = Math.min(d * factor, ceilHead), sAvail = Math.min(d, surplus);
      const useC = p.policy === "ceiling" || p.policy === "both", useS = p.policy === "surplus" || p.policy === "both";
      avail = Math.max(useC ? cAvail : 0, useS ? sAvail : 0);
      const cGate = !useC ? "closed" : used < T ? "open" : used < C ? "taper" : "closed";
      gate = cGate !== "closed" ? cGate : useS && surplus > 0.05 ? "surplus" : "closed";
    }
    const sd = Math.max(0, Math.min(d, avail, 100 - used)); used += sd; oth += sd;
    const headNow = p.policy === "static" ? Math.max(0, p.slice - oth) : Math.max(p.policy === "surplus" ? 0 : ceilHead, p.policy === "ceiling" ? 0 : surplus);
    S.push({ own, oth, used, gate, forecast, surplus, head: headNow, left: 100 - used });
  }
  return { S, ownerShort, lost: 100 - used, othUsed: oth, ownUsed: own, demand: p.demand, C, T };
}

/* ---------------- controls ---------------- */
function buildControls() {
  const groups = [...new Set(FIELDS.map((f) => f.group))];
  $("#controls").innerHTML = groups.map((g) => `<fieldset><legend>${g}</legend>${FIELDS.filter((f) => f.group === g).map((f) => f.type === "select"
    ? `<label class="field" data-f="${f.id}"><span>${f.label}</span><select id="f-${f.id}">${f.options.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>`
    : `<div class="field" data-f="${f.id}"><div class="top-line"><label for="f-${f.id}">${f.label}</label><span class="num" id="o-${f.id}"></span></div><input type="range" id="f-${f.id}" min="${f.min}" max="${f.max}" step="${f.step}">${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("")}</fieldset>`).join("");
  $("#controls").addEventListener("input", (e) => { const id = e.target.id.replace("f-", ""); const f = FIELDS.find((x) => x.id === id); if (!f) return;
    p[id] = f.type === "select" ? e.target.value : +e.target.value; preset = null; sync(); });
  $("#presets").innerHTML = PRESETS.map((x) => `<button type="button" class="btn" data-preset="${x.id}">${x.label}</button>`).join("");
  $("#presets").addEventListener("click", (e) => { const b = e.target.closest("[data-preset]"); if (!b) return; preset = b.dataset.preset; Object.assign(p, PRESETS.find((x) => x.id === preset).v); stop(); $("#t").value = N - 1; sync(); });
}
function sync() {
  if (p.taper >= p.ceiling) p.taper = Math.max(0, p.ceiling - 5);
  for (const f of FIELDS) {
    const el = $(`#f-${f.id}`); el.value = p[f.id];
    if (f.unit !== undefined) $(`#o-${f.id}`).textContent = `${p[f.id]}${f.unit}`;
    $(`[data-f="${f.id}"]`).hidden = !!f.show && !f.show.includes(p.policy);
  }
  document.querySelectorAll("[data-preset]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.preset === preset)));
  draw();
}

/* ---------------- drawing ---------------- */
const GATE_FILL = { open: "var(--ok)", taper: "var(--warn)", surplus: "var(--info)", closed: "var(--surface-3)" };
const GATE_TEXT = { open: "Open", taper: "Taper: others slowed", surplus: "Surplus only", closed: "Closed: owner only" };
let R;
function draw() {
  R = simulate(); const t = +$("#t").value; const S = R.S;
  const area = (lo, hi) => { let d = `M0 ${y(lo(0))}`; for (let i = 0; i <= t; i++) d += ` L${x(i).toFixed(1)} ${y(hi(i)).toFixed(1)}`; for (let i = t; i >= 0; i--) d += ` L${x(i).toFixed(1)} ${y(lo(i)).toFixed(1)}`; return d + "Z"; };
  const grid = [0, 25, 50, 75, 100].map((v) => `<line x1="0" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="var(--viz-grid)" stroke-width="1"/><text x="6" y="${y(v) - 4}" font-size="11" fill="var(--text-faint)">${v}%</text>`).join("");
  const s = S[t];
  let lines = "";
  if (p.policy === "ceiling" || p.policy === "both") lines += `<line x1="0" x2="${W}" y1="${y(R.C)}" y2="${y(R.C)}" stroke="var(--danger)" stroke-width="2"/><text x="${W - 6}" y="${y(R.C) - 5}" text-anchor="end" font-size="11" fill="var(--danger)">ceiling ${R.C}%</text>
    <line x1="0" x2="${W}" y1="${y(R.T)}" y2="${y(R.T)}" stroke="var(--warn)" stroke-width="1.5" stroke-dasharray="6 4"/><text x="${W - 6}" y="${y(R.T) - 5}" text-anchor="end" font-size="11" fill="var(--warn)">taper ${R.T}%</text>`;
  if (p.policy === "static") lines += `<line x1="0" x2="${W}" y1="${y(p.slice)}" y2="${y(p.slice)}" stroke="var(--quota-grant)" stroke-width="1.5" stroke-dasharray="2 4"/><text x="${W - 6}" y="${y(p.slice) - 5}" text-anchor="end" font-size="11" fill="var(--text-muted)">group slice ${p.slice}% (counts group use only)</text>`;
  if (p.policy === "surplus" || p.policy === "both") {
    const fy = Math.min(100, s.used + s.forecast);
    lines += `<rect x="${x(t)}" y="${y(100)}" width="${W - x(t)}" height="${Math.max(0, y(fy) - y(100))}" fill="var(--info)" opacity="0.12"/>
      <line x1="${x(t)}" x2="${W}" y1="${y(fy)}" y2="${y(fy)}" stroke="var(--text-muted)" stroke-width="1.5" stroke-dasharray="1 4"/>
      <text x="${Math.min(W - 6, x(t) + 8)}" y="${y(fy) + 14}" font-size="11" fill="var(--text-muted)" text-anchor="${x(t) > W - 200 ? "end" : "start"}">owner forecast at reset ${fy.toFixed(0)}%</text>
      ${s.surplus > 1 ? `<text x="${Math.min(W - 6, x(t) + 8)}" y="${y(100) + 14}" font-size="11" fill="var(--info)" text-anchor="${x(t) > W - 200 ? "end" : "start"}">surplus ${s.surplus.toFixed(0)}% would be lost</text>` : ""}`;
  }
  $("#chart").innerHTML = `${grid}
    <path d="${area(() => 0, (i) => S[i].own)}" fill="var(--quota-owner)" opacity="0.85"/>
    <path d="${area((i) => S[i].own, (i) => S[i].used)}" fill="var(--quota-grant)" opacity="0.85"/>
    <line x1="0" x2="${W}" y1="${y(100)}" y2="${y(100)}" stroke="var(--border-strong)" stroke-width="1"/>
    ${lines}
    <line x1="${x(t)}" x2="${x(t)}" y1="${y(105)}" y2="${Y0}" stroke="var(--text)" stroke-width="1" opacity="0.6"/>`;
  $("#strip").innerHTML = S.map((v, i) => `<rect x="${x(i) - W / N / 2}" width="${W / N + 0.5}" y="0" height="18" fill="${GATE_FILL[v.gate]}" opacity="${i <= t ? 1 : 0.25}"/>`).join("");
  const labels = p.win === "week" ? ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "reset"] : ["0 h", "1 h", "2 h", "3 h", "4 h", "reset"];
  $("#axis").innerHTML = labels.map((l) => `<span>${l}</span>`).join("");
  const frac = t / (N - 1); const when = p.win === "week" ? `${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][Math.min(6, Math.floor(frac * 7))]}, ${Math.round((1 - frac) * 168)} h to reset` : `${Math.round((1 - frac) * 300)} min to reset`;
  $("#t-label").textContent = when;
  const per = s.head / p.people;
  $("#now").innerHTML = `<span class="chip">Used <b>${s.used.toFixed(0)}%</b></span><span class="chip">Owner <b>${s.own.toFixed(0)}%</b></span><span class="chip">Group <b>${s.oth.toFixed(0)}%</b></span>
    <span class="chip">Others may still use <b>${s.head.toFixed(0)}%</b></span><span class="chip">Per person <b>${per.toFixed(1)}%</b></span>
    <span class="chip"><i class="sw g-${s.gate}" aria-hidden="true"></i>${GATE_TEXT[s.gate]}</span>`;
  const served = R.demand ? (R.othUsed / R.demand) * 100 : 100;
  $("#results").innerHTML = `
    <div class="stat ${served > 60 ? "good" : ""}"><span>Group got</span><b>${R.othUsed.toFixed(0)}%</b><small>${served.toFixed(0)}% of what they wanted</small></div>
    <div class="stat ${R.ownerShort > 0.5 ? "bad" : "good"}"><span>Owner left short</span><b>${R.ownerShort.toFixed(0)}%</b><small>${R.ownerShort > 0.5 ? "Window ran out before the owner was done" : "The owner always had quota"}</small></div>
    <div class="stat ${R.lost > 25 ? "bad" : ""}"><span>Lost at reset</span><b>${R.lost.toFixed(0)}%</b><small>Paid for, never used</small></div>
    <div class="stat"><span>Owner used</span><b>${R.ownUsed.toFixed(0)}%</b><small>of ${p.owner}% needed</small></div>`;
  $("#chart-desc").textContent = `Window usage over time. Owner used ${R.ownUsed.toFixed(0)}%, group ${R.othUsed.toFixed(0)}%, owner short ${R.ownerShort.toFixed(0)}%, lost at reset ${R.lost.toFixed(0)}%.`;
}

let timer = null;
const stop = () => { clearInterval(timer); timer = null; $("#play").textContent = "Play"; $("#play").setAttribute("aria-label", "Play"); };
$("#play").addEventListener("click", () => {
  if (timer) return stop();
  if (+$("#t").value >= N - 1) $("#t").value = 0;
  $("#play").textContent = "Pause"; $("#play").setAttribute("aria-label", "Pause");
  timer = setInterval(() => { const v = +$("#t").value + 1; if (v > N - 1) return stop(); $("#t").value = v; draw(); }, 45);
});
$("#t").addEventListener("input", () => { stop(); draw(); });

/* ---------------- routing ---------------- */
const rp = { strategy: "sticky", a: 40, b: 35, c: 20, convs: 6, turns: 10 };
const RFIELDS = [
  { id: "a", label: "Account A headroom", unit: "%", min: 0, max: 100, step: 5 },
  { id: "b", label: "Account B headroom", unit: "%", min: 0, max: 100, step: 5 },
  { id: "c", label: "Account C headroom", unit: "%", min: 0, max: 100, step: 5 },
  { id: "convs", label: "Conversations at once", unit: "", min: 1, max: 8, step: 1 },
  { id: "turns", label: "Turns per conversation", unit: "", min: 2, max: 14, step: 1 },
];
const STRATS = [["rr", "Round robin"], ["sticky", "Sticky, most headroom first"]];
function route() {
  const cap = [rp.a, rp.b, rp.c].map((h) => h * 14); // quota units per account
  const last = Array(rp.convs).fill(-1), pin = Array(rp.convs).fill(-1), pinned = [0, 0, 0];
  const convCost = 30 + 15 * (rp.turns - 1); // rough quota a pinned conversation will still need
  const grid = Array.from({ length: rp.convs }, () => []);
  let ptr = 0, hits = 0, turnsServed = 0, cost = 0, ideal = 0, refused = 0;
  const r = rnd(7); // turns arrive in a different order each round, as real traffic does
  for (let k = 0; k < rp.turns; k++) for (const c of Array.from({ length: rp.convs }, (_, i) => i).sort(() => r() - 0.5)) {
    const ctx = 20 + 6 * k, fresh = 6, out = 4; // thousand tokens: context so far, new input, output
    const costFor = (acc) => (k > 0 && acc === last[c] ? ctx * 0.1 + fresh : ctx + fresh) + out;
    let acc = -1;
    if (rp.strategy === "rr") { for (let i = 0; i < 3; i++) { const a = (ptr + i) % 3; if (cap[a] >= costFor(a)) { acc = a; ptr = a + 1; break; } } }
    else {
      if (pin[c] >= 0 && cap[pin[c]] >= costFor(pin[c])) acc = pin[c];
      else { // most headroom after what already-pinned conversations will need
        if (pin[c] >= 0) pinned[pin[c]]--;
        const score = (a) => cap[a] - pinned[a] * convCost;
        let best = -1; for (let a = 0; a < 3; a++) if (cap[a] >= costFor(a) && (best < 0 || score(a) > score(best))) best = a;
        acc = best; pin[c] = best; if (best >= 0) pinned[best]++; }
    }
    if (acc < 0) { grid[c].push({ acc: -1 }); refused++; continue; }
    const warm = k > 0 && acc === last[c]; const cst = costFor(acc);
    ideal += (k > 0 ? ctx * 0.1 + fresh : ctx + fresh) + out;
    cap[acc] -= cst; cost += cst; hits += warm ? 1 : 0; turnsServed++; last[c] = acc;
    grid[c].push({ acc, cold: !warm && k > 0, first: k === 0 });
  }
  return { grid, hits, turnsServed, cost, ideal, refused, possible: rp.convs * (rp.turns - 1) };
}
function buildRouting() {
  $("#strategy").innerHTML = STRATS.map(([v, l]) => `<button type="button" data-strat="${v}">${l}</button>`).join("");
  $("#strategy").addEventListener("click", (e) => { const b = e.target.closest("[data-strat]"); if (!b) return; rp.strategy = b.dataset.strat; drawRouting(); });
  $("#rcontrols").innerHTML = `<fieldset><legend>Accounts and load</legend>${RFIELDS.map((f) => `<div class="field"><div class="top-line"><label for="r-${f.id}">${f.label}</label><span class="num" id="ro-${f.id}"></span></div><input type="range" id="r-${f.id}" min="${f.min}" max="${f.max}" step="${f.step}" value="${rp[f.id]}"></div>`).join("")}</fieldset>`;
  $("#rcontrols").addEventListener("input", (e) => { const id = e.target.id.replace("r-", ""); rp[id] = +e.target.value; drawRouting(); });
  $("#rlegend").innerHTML = `<span><i class="sw a0"></i>Account A</span><span><i class="sw a1"></i>Account B</span><span><i class="sw a2"></i>Account C</span><span><i class="sw cold"></i>Cache miss (switched account)</span><span><i class="sw g-closed"></i>No account had room</span>`;
}
function drawRouting() {
  document.querySelectorAll("[data-strat]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.strat === rp.strategy)));
  RFIELDS.forEach((f) => { $(`#ro-${f.id}`).textContent = `${rp[f.id]}${f.unit}`; });
  const r = route(); const L = "ABC";
  $("#rgrid").style.setProperty("--turns", rp.turns);
  $("#rgrid").innerHTML = `<div class="grow-row" aria-hidden="true"><span></span>${Array.from({ length: rp.turns }, (_, i) => `<span style="text-align:center">${i + 1}</span>`).join("")}</div>` +
    r.grid.map((row, c) => `<div class="grow-row"><span>Conversation ${c + 1}</span>${row.map((cell) => cell.acc < 0 ? `<span class="cell none">–</span>` : `<span class="cell a${cell.acc}${cell.cold ? " cold" : ""}">${L[cell.acc]}</span>`).join("")}</div>`).join("");
  const rate = r.possible ? (r.hits / r.possible) * 100 : 0;
  $("#rgrid").setAttribute("aria-label", `${STRATS.find((s) => s[0] === rp.strategy)[1]}: ${rate.toFixed(0)}% of follow-up turns hit the cache, ${r.refused} turns had no account with room.`);
  $("#rresults").innerHTML = `
    <div class="stat ${rate > 70 ? "good" : "bad"}"><span>Follow-up turns with cache hit</span><b>${rate.toFixed(0)}%</b><small>${r.hits} of ${r.possible}</small></div>
    <div class="stat"><span>Quota used</span><b>${Math.round(r.cost)}</b><small>units, best case ${Math.round(r.ideal)}</small></div>
    <div class="stat ${r.cost / r.ideal > 1.5 ? "bad" : "good"}"><span>Extra cost from cache misses</span><b>${Math.round((r.cost / Math.max(1, r.ideal) - 1) * 100)}%</b><small>vs every follow-up cached</small></div>
    <div class="stat ${r.refused ? "bad" : "good"}"><span>Turns with no room</span><b>${r.refused}</b><small>${r.refused ? "Group capacity ran out" : "Everything was served"}</small></div>`;
}

buildControls(); sync(); buildRouting(); drawRouting();
