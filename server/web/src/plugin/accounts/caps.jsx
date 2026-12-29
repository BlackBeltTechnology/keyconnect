// Per-group caps of a shared provider (task 8.2a, design D18, D30): a whole percent of the weekly budget, or of every
// limit window of a sign-in. No own cap = the even split.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { GROUPS, gid } from "../store.js";
import { Button } from "../ui/button.jsx";
import { Table } from "../ui/display.jsx";
import { FieldError, Input } from "../ui/field.jsx";
import { Icon } from "../ui/icon.jsx";
import { even, isPlan, money, save } from "./state.js";

const same = (x, y) => Object.keys(x).every((g) => Number(x[g]) === Number(y[g]));

export function Caps({ account: a }) {
  const plan = isPlan(a), what = plan ? "limit" : "budget";
  const saved = Object.fromEntries(GROUPS.map((g) => [g.name, String(a.groupCap[g.name] ?? even())]));
  const split = Object.fromEntries(GROUPS.map((g) => [g.name, String(even())]));
  const [draft, setDraft] = useState(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const values = draft?.values || saved, isEven = same(values, split), dirty = !same(values, saved);

  const used = (g) => (plan ? a.groupUsed[g] : a.groupSpent[g]) || 0;
  const usedText = (g) => (plan ? `${used(g)}%` : money(used(g)));
  const problem = (g) => {
    const v = values[g].trim(), n = Number(v), min = Math.ceil(plan ? used(g) : (used(g) / a.budget) * 100);
    if (n === even() && v === split[g]) return ""; // the even split may have decimals
    if (v === "" || !Number.isInteger(n) || n < 0 || n > 100) return "Enter a whole percent from 0 to 100.";
    return n < min ? `${g} has ${plan ? "used" : "spent"} ${usedText(g)} this week, so its cap can't go below ${min}%${plan ? "" : ` (${money((a.budget * min) / 100)})`}.` : "";
  };
  const errors = Object.fromEntries(GROUPS.map((g) => [g.name, dirty && Number(values[g.name]) !== Number(saved[g.name]) ? problem(g.name) : ""]));

  // the bar floats over the end of the panel: keep the field in use clear of it
  useEffect(() => { if (dirty) document.activeElement?.closest("[data-slot=input]")?.scrollIntoView({ block: "center" }); }, [dirty]);

  const edit = (g, v) => { setError(""); setDraft({ reset: draft?.reset || false, values: { ...values, [g]: v } }); };
  const reset = () => { setError(""); setDraft({ reset: true, values: split }); };
  const submit = async () => {
    const own = (g) => (values[g] === split[g] ? null : Number(values[g]));
    const caps = draft.reset ? { "*": null, ...Object.fromEntries(GROUPS.map((g) => [gid(g.name), own(g.name)])) }
      : Object.fromEntries(GROUPS.filter((g) => Number(values[g.name]) !== Number(saved[g.name])).map((g) => [gid(g.name), own(g.name)]));
    setBusy(true);
    const r = await save(() => api.setCaps(a.id, caps));
    setBusy(false);
    if (r?.error) setError(r.error); else setDraft(null);
  };

  return (
    <section aria-labelledby="h-caps" className="tw:flex tw:flex-col tw:gap-3">
      <h3 id="h-caps" className="tw:m-0 tw:text-sm tw:font-semibold">Each group's cap this week</h3>
      <div className="tw:flex tw:items-start tw:justify-between tw:gap-3 tw:max-sm:flex-col">
        <p className="tw:m-0 tw:text-sm tw:text-muted-foreground">{isEven ? `Even split: each group may use ${even()}% ${plan ? "of the weekly limit" : `(${money((a.budget * even()) / 100)}) a week`}.` : `Custom caps. Each is a share of the weekly ${what}.`} Caps may add up to more than 100%; all groups together still stop at {plan ? "the plan's own limit" : `${money(a.budget)} a week`}.</p>
        {!isEven && <Button size="sm" variant="ghost" className="tw:max-sm:-ml-2" onClick={reset}>Reset to even split</Button>}
      </div>
      <Table caption="Group caps" rows={GROUPS} columns={[
        { label: "Group", value: (g) => g.name, render: (g) => g.name },
        { label: "Cap a week", width: "tw:sm:w-1/2", render: ({ name: g }) => (
          <div className="tw:flex tw:flex-col tw:gap-1">
            <span className="tw:flex tw:items-center tw:gap-2 tw:whitespace-nowrap">
              <Input id={`cap-${g}`} inputMode="decimal" className="tnum tw:w-20" value={values[g]} onChange={(e) => edit(g, e.target.value)} aria-label={`${g}'s weekly cap, percent of the ${what}`} aria-invalid={errors[g] ? true : undefined} aria-describedby={errors[g] ? `cap-${g}-err` : undefined} />
              <span className="muted">%</span>{!plan && !errors[g] && <span className="muted tnum tw:text-sm">{money((a.budget * Number(values[g])) / 100)} a week</span>}</span>
            {errors[g] && <FieldError id={`cap-${g}-err`}>{errors[g]}</FieldError>}
          </div>) },
        { label: plan ? "Used" : "Spent", right: true, render: (g) => <span className="tnum">{usedText(g.name)}</span> },
      ]} />
      {dirty && <div role="region" aria-label="Unsaved changes" className="tw:sticky tw:bottom-0 tw:flex tw:flex-wrap tw:items-center tw:justify-between tw:gap-3 tw:rounded-lg tw:border tw:border-solid tw:border-input tw:bg-muted tw:px-4 tw:py-3 tw:text-sm tw:shadow-lg">
        <span className="tw:flex tw:items-center tw:gap-2"><Icon name="alert-circle" className="tw:text-warning" />Unsaved changes</span>
        {error && <FieldError id="caps-err">{error}</FieldError>}
        <span className="tw:flex tw:gap-2"><Button variant="ghost" onClick={() => { setError(""); setDraft(null); }}>Discard</Button><Button variant="default" disabled={busy || Object.values(errors).some(Boolean)} onClick={submit}>Save</Button></span>
      </div>}
    </section>
  );
}
