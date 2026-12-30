// "Add a provider shared with all groups" (design D30): pick a provider, then its form; a sign-in continues at the
// provider (sign-in.jsx). The key lives only in this component's state until it is sent.
import { useEffect, useRef, useState } from "react";
import { Collapsible } from "@base-ui/react/collapsible";
import { count } from "../../lib/format.js";
import { api } from "../api.js";
import { message } from "../ctx.js";
import { toast } from "../kit.js";
import { ACCOUNTS, GROUPS } from "../store.js";
import { Button } from "../ui/button.jsx";
import { Dialog } from "../ui/dialog.jsx";
import { Alert } from "../ui/display.jsx";
import { Field, Input } from "../ui/field.jsx";
import { Icon, ProviderMark } from "../ui/icon.jsx";
import { Select } from "../ui/select.jsx";
import { SignIn } from "./sign-in.jsx";
import { close, save } from "./state.js";

const TITLE = "Add a provider shared with all groups";
const CUSTOM = "custom_openai"; // any OpenAI-compatible endpoint: always the last choice
/** Some of the server's names are raw ids: "amazon_nova" reads "Amazon nova". */
const tidy = (p) => (p.id === CUSTOM ? "Other (OpenAI-compatible)" : p.name === p.id ? (p.name[0].toUpperCase() + p.name.slice(1)).replaceAll("_", " ") : p.name);

function Tile({ provider: p, onPick }) {
  const n = ACCOUNTS.filter((a) => a.shared && a.provider === p.id).length;
  return (
    <button type="button" aria-label={p.name} onClick={() => onPick(p)} className="tw:flex tw:min-h-11 tw:min-w-0 tw:cursor-pointer tw:items-center tw:gap-2 tw:rounded-md tw:border tw:border-solid tw:border-border tw:bg-surface tw:p-2 tw:text-left tw:text-sm tw:text-foreground tw:hover:border-input tw:hover:bg-muted tw:focus-visible:outline-2 tw:focus-visible:outline-ring">
      <ProviderMark id={p.id} name={p.name} icon={p.id === CUSTOM ? "plug" : undefined} />
      <span className="tw:min-w-0 tw:leading-tight tw:wrap-anywhere">{p.name}{n > 0 && <small className="tw:block tw:text-xs tw:text-muted-foreground">{n} shared now</small>}</span>
    </button>
  );
}

const Group = ({ id, title, action, list, onPick }) => list.length > 0 && (
  <section aria-labelledby={id}>
    <div className="tw:mb-2 tw:flex tw:min-h-7 tw:items-center tw:justify-between"><h3 id={id} className="tw:m-0 tw:text-sm tw:font-semibold">{title}</h3>{action}</div>
    <div className="tw:grid tw:grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] tw:gap-2 tw:max-sm:grid-cols-2">{list.map((p) => <Tile key={p.id} provider={p} onPick={onPick} />)}</div>
  </section>
);

function Picker({ providers, search, setSearch, all, setAll, onPick }) {
  const q = search.trim().toLowerCase(), hit = (p) => p.name.toLowerCase().includes(q);
  const keys = providers.filter((p) => p.sign_in === "api_key" && p.id !== CUSTOM), custom = providers.filter((p) => p.id === CUSTOM);
  const logins = providers.filter((p) => p.sign_in !== "api_key" && hit(p));
  const popular = keys.filter((p) => p.popular).sort((a, b) => a.popular - b.popular);
  const shown = q ? keys.filter(hit) : all ? keys : popular;
  const input = useRef(null);
  return (
    <>
      <div className="tw:relative">
        <Icon name="search" className="tw:pointer-events-none tw:absolute tw:top-1/2 tw:left-3 tw:-translate-y-1/2 tw:text-muted-foreground" />
        <Input ref={input} id="sp-q" type="search" className="tw:pl-9" placeholder={`Search ${providers.length} providers`} aria-label="Search providers" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      <p className="sr-only" role="status">{q ? count(logins.length + shown.length, "provider matches", "providers match") : ""}</p>
      {q && !logins.length && !shown.length && <p className="tw:m-0 tw:text-sm tw:text-muted-foreground">No provider matches "{search.trim()}". Most others work as an OpenAI-compatible endpoint.</p>}
      <Group id="sp-g-login" title="Sign in with an account" list={logins} onPick={onPick} />
      <Group id="sp-g-key" title="Use an API key" list={[...shown, ...custom]} onPick={onPick}
        action={!q && !all && <Button size="sm" variant="ghost" onClick={() => { setAll(true); input.current?.focus(); }}>Show all {providers.length}</Button>} />
    </>
  );
}

/** LiteLLM's hints are written for its own config file; keep only examples, as the placeholder. */
const example = (hint) => { const m = /^For example (?!Enter)(.+)$/.exec(hint || ""); return m ? m[1] : undefined; };
const needed = (p) => p.fields.filter((f) => p.fields.length <= 4 || f.required || f.name === "api_key");

function FormField({ field: f, value, onChange }) {
  const id = `sp-${f.name}`, shared = { id, label: f.label, optional: !f.required && f.name !== "api_key" };
  if (f.options) return <Field {...shared}><Select id={id} label={f.label} value={value || null} options={f.options.map((o) => [o, o])} onChange={onChange} /></Field>;
  if (f.kind === "json") return <Field {...shared} hint="Stored encrypted, never shown again."><textarea id={id} rows={4} value={value} onChange={(e) => onChange(e.target.value)} className="tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-3 tw:text-sm tw:text-foreground tw:focus-visible:outline-2 tw:focus-visible:outline-ring" /></Field>;
  return <Field {...shared} type={f.kind === "secret" ? "password" : "text"} hint={f.name === "api_key" ? "Stored encrypted, never shown again." : f.name.endsWith("_price_per_1m") ? f.hint : undefined} placeholder={f.kind === "secret" ? undefined : example(f.hint)} value={value} onChange={(e) => onChange(e.target.value)} />;
}

export function AddShared() {
  const [providers, setProviders] = useState(null), [search, setSearch] = useState(""), [all, setAll] = useState(false);
  const [picked, setPicked] = useState(null), [form, setForm] = useState({}), [error, setError] = useState(""), [busy, setBusy] = useState(false), [login, setLogin] = useState(null);
  useEffect(() => { api.catalogue().then((l) => setProviders(l.map((p) => ({ ...p, name: tidy(p) })).sort((a, b) => a.name.localeCompare(b.name, "en", { sensitivity: "base" })))).catch((e) => setError(message(e))); }, []);
  useEffect(() => { if (providers) document.getElementById(picked ? "sp-name" : "sp-q")?.focus(); }, [picked, providers]);

  if (login) return <SignIn started={login} name={picked.name} title={`Sign in to ${picked.name}`} done={`${form.name?.trim() || `${picked.name} (shared)`} is shared with all groups.`} />;
  if (!picked) return (
    <Dialog wide title={TITLE} onClose={close}>
      {providers ? <Picker {...{ providers, search, setSearch, all, setAll }} onPick={(p) => { setForm({}); setError(""); setPicked(p); }} /> : error ? <Alert tone="danger">{error}</Alert> : <p role="status" className="muted">Loading…</p>}
    </Dialog>
  );

  const p = picked, signIn = p.sign_in !== "api_key", what = p.needs_weekly_budget ? "the budget" : "its limits";
  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));
  const main = needed(p), more = p.fields.filter((f) => !main.includes(f));
  const submit = async (e) => {
    e.preventDefault();
    const missing = p.fields.find((f) => f.required && !form[f.name]?.trim());
    if (missing) { setError(`Enter the ${missing.label}.`); return; }
    const cap = { half: 50, none: 100 }[form.cap] ?? null, label = form.name?.trim() || null;
    setError(""); setBusy(true);
    try {
      if (signIn) { setLogin(await api.startShared({ provider: p.id, label, group_cap_pct: cap, terms_confirmed: true })); return; }
      const { api_key, ...fields } = Object.fromEntries(p.fields.map((f) => [f.name, form[f.name]?.trim()]).filter(([, v]) => v));
      const r = await save(() => api.addShared({ provider: p.id, label, api_key, fields, weekly_budget_usd: p.needs_weekly_budget ? Number(form.budget ?? 200) : null, group_cap_pct: cap, terms_confirmed: true }));
      if (r?.error) { setError(r.error); return; }
      close(); toast(`${label || `${p.name} (shared)`} is shared with all groups.`);
    } catch (err) { setError(message(err)); } finally { setBusy(false); }
  };
  const share = GROUPS.length > 1 ? `An even share (1/${GROUPS.length} of ${what} each)` : `All of ${what}, until there are more groups`;
  return (
    <Dialog title={TITLE} onClose={close} foot={<><Button variant="ghost" onClick={close}>Cancel</Button><Button variant="default" type="submit" form="sp-form" disabled={busy}>{signIn ? `Sign in to ${p.name}` : busy ? "Checking…" : "Check and add"}</Button></>}>
      <div className="tw:flex tw:items-center tw:gap-3 tw:rounded-md tw:border tw:border-solid tw:border-border tw:p-3">
        <ProviderMark id={p.id} name={p.name} icon={p.id === CUSTOM ? "plug" : undefined} />
        <div className="tw:min-w-0 tw:flex-1"><b className="tw:block tw:font-semibold tw:wrap-anywhere">{p.name}</b><small className="tw:text-xs tw:text-muted-foreground">{signIn ? "Sign in with an account" : "API key"}</small></div>
        <Button size="sm" variant="ghost" icon="chevron-left" onClick={() => { setError(""); setPicked(null); }}>Change</Button>
      </div>
      {error && <Alert tone="danger">{error}</Alert>}
      <form id="sp-form" noValidate onSubmit={submit} className="tw:flex tw:flex-col tw:gap-4">
        <Field id="sp-name" label="Name" optional maxLength={40} placeholder={p.id === CUSTOM ? "Company gateway" : `Company ${p.name}${signIn ? "" : " key"}`} hint={`Empty: "${p.id === CUSTOM ? "Custom Openai" : p.name} (shared)".`} value={form.name || ""} onChange={(e) => set("name")(e.target.value)} />
        {main.map((f) => <FormField key={f.name} field={f} value={form[f.name] || ""} onChange={set(f.name)} />)}
        {more.length > 0 && <Collapsible.Root><Collapsible.Trigger render={<Button size="sm" variant="ghost" icon="chevron-down" className="tw:-ml-2" />}>More fields</Collapsible.Trigger>
          <Collapsible.Panel className="tw:flex tw:flex-col tw:gap-4 tw:pt-3">{more.map((f) => <FormField key={f.name} field={f} value={form[f.name] || ""} onChange={set(f.name)} />)}</Collapsible.Panel></Collapsible.Root>}
        {p.needs_weekly_budget && <Field id="sp-budget" label="Weekly budget in dollars" inputMode="decimal" value={form.budget ?? "200"} onChange={(e) => set("budget")(e.target.value)} />}
        <Field id="sp-cap" label="Each group may use" hint="Change it per group later."><Select id="sp-cap" label="Each group may use" value={form.cap || "even"} onChange={set("cap")} options={[["even", share], ["half", "Up to half each"], ["none", "No cap"]]} /></Field>
        {p.terms && <Alert title={`Check ${p.name}'s terms first`}>{p.name} may block a personal plan that a whole company uses.</Alert>}
      </form>
    </Dialog>
  );
}
