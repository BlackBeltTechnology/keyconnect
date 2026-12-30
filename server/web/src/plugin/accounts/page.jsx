// The Accounts page (admin-plugin "Accounts and providers page", design D30, D33): every connected account by provider.
import { S } from "../ctx.js";
import { ACCOUNTS, GIFTS, GROUPS, PROVIDERS, PROVIDER_STATE, PROVIDER_STATS } from "../store.js";
import { Collapsible } from "@base-ui/react/collapsible";
import { cn } from "../ui/cn.js";
import { Button } from "../ui/button.jsx";
import { Icon, ProviderMark } from "../ui/icon.jsx";
import { Select } from "../ui/select.jsx";
import { Badge, Table } from "../ui/display.jsx";
import { Quota, SignInAgain, Status } from "./parts.jsx";
import { bump, isPlan, save, show, signedOut, whose } from "./state.js";
import { api } from "../api.js";
import { toast } from "../kit.js";

const STATUSES = [["all", "Any status"], ["active", "Active"], ["signed_out", "Shared, signed out"], ["refresh_failing", "Refresh failing"], ["needs_login", "Needs a new sign-in"], ["admin_disabled", "Paused by an admin"]];
const MUTED = "tw:text-sm tw:text-muted-foreground";

const second = (a) => (a.shared ? `Shared with all groups${isPlan(a) && a.managedBy ? ` · managed by ${a.managedBy}` : a.keyEnd ? ` · key ends ${a.keyEnd}` : ""}` : `${whose(a)}${!a.groupAccount && a.tier ? ` · ${a.tier}` : ""}`);
const open = (a) => show("account", { id: a.id });
const COLUMNS = [
  { label: "Account", value: (a) => `${a.name} ${second(a)}`, width: "tw:sm:w-[30%] tw:lg:w-[32%]", render: (a) => (
    <button type="button" data-row-main onClick={() => open(a)} className="tw:flex tw:cursor-pointer tw:flex-col tw:items-start tw:gap-0.5 tw:border-0 tw:bg-transparent tw:p-0 tw:text-left tw:text-foreground tw:hover:text-primary tw:focus-visible:rounded-sm tw:focus-visible:outline-2 tw:focus-visible:outline-offset-2 tw:focus-visible:outline-ring">
      <span className="tw:text-md tw:font-medium tw:wrap-anywhere">{a.name}</span><small className="tw:text-xs tw:text-muted-foreground tw:wrap-anywhere">{second(a)}</small></button>) },
  { label: "Status", filter: "choice", value: (a) => (a.signedOut ? "Signed out" : STATUSES.find(([v]) => v === a.status)?.[1] || a.status), width: "tw:sm:w-[24%] tw:lg:w-[16%]", render: (a) => <Status account={a} /> },
  { label: "Quota, or price per token", filter: false, value: (a) => a.spent7d, width: "tw:sm:w-[28%] tw:lg:w-[34%]", render: (a) => (a.signedOut ? <SignInAgain account={a} /> : <Quota account={a} />) },
  { label: "Others may use", right: true, value: (a) => a.limit, width: "tw:sm:w-[18%]", render: (a) => (a.shared ? <span className={MUTED}>each group's cap</span> : a.limit == null ? <span className={MUTED}>all, when shared</span>
    : <span className="tnum">{a.plan === "metered" && a.budget ? `$${(a.budget * a.limit) / 100}` : `${a.limit}%`}</span>) },
];

const Filter = ({ id, label, options }) => (
  <div className="tw:flex tw:w-52 tw:min-w-0 tw:flex-col tw:gap-1 tw:max-sm:w-auto tw:max-sm:last:col-span-2"><label id={`f-${id}-label`} htmlFor={`f-${id}`} className="tw:text-sm tw:font-medium">{label}</label>
    <Select id={`f-${id}`} label={label} value={S.pool[id]} options={options} onChange={(v) => { S.pool[id] = v; bump(); }} /></div>
);

function Provider({ id, rows }) {
  const name = PROVIDERS[id].name, stats = PROVIDER_STATS[id] || {}, paused = PROVIDER_STATE[id]?.paused, isOpen = !S.provClosed.has(id);
  const total = ACCOUNTS.filter((a) => a.provider === id).length;
  const out = rows.filter((a) => a.signedOut), attention = rows.filter((a) => a.status !== "active" && !a.signedOut).length;
  const resume = async () => { const r = await save(() => api.resumeProvider(id)); if (r?.error) toast(r.error, "warn"); };
  return (
    <Collapsible.Root open={isOpen} onOpenChange={(v) => { if (v) S.provClosed.delete(id); else S.provClosed.add(id); bump(); }}
      render={<section data-slot="provider-panel" className="panel" aria-labelledby={`prov-${id}`} />}>
      <header data-slot="provider-head" className={cn("tw:flex tw:items-center tw:gap-3 tw:px-4 tw:py-3 tw:max-sm:flex-wrap", isOpen && "tw:border-0 tw:border-b tw:border-solid tw:border-border")}>
        <h3 id={`prov-${id}`} className="tw:m-0 tw:min-w-0 tw:flex-1 tw:text-md">
          <Collapsible.Trigger data-slot="provider-toggle" className="tw:group tw:-mx-1.5 tw:flex tw:min-h-9 tw:max-w-full tw:cursor-pointer tw:items-center tw:gap-2 tw:rounded-sm tw:border-0 tw:bg-transparent tw:px-1.5 tw:text-left tw:text-md tw:font-semibold tw:text-foreground tw:hover:bg-muted tw:focus-visible:outline-2 tw:focus-visible:outline-ring tw:max-sm:min-h-11">
            <Icon name="chevron-right" className="tw:text-muted-foreground tw:transition-transform tw:group-aria-expanded:rotate-90 tw:motion-reduce:transition-none" />
            <ProviderMark id={id} name={name} />
            <span className="tw:flex tw:min-w-0 tw:flex-col"><span className="tw:wrap-anywhere">{name}</span><small className="tw:text-xs tw:font-normal tw:text-muted-foreground">{total} {total === 1 ? "account" : "accounts"}</small></span></Collapsible.Trigger>
        </h3>
        <span className="tw:flex tw:flex-wrap tw:gap-2 tw:max-sm:order-last tw:max-sm:basis-full tw:empty:hidden">{paused && <Badge>Paused for everyone</Badge>}
          {!isOpen && attention > 0 && <Badge tone="warn" icon="alert-triangle">{attention} need{attention === 1 ? "s" : ""} attention</Badge>}
          {!isOpen && out.length > 0 && <Badge tone="danger" icon="alert-circle">{out.length} signed out</Badge>}</span>
        {paused ? <Button size="sm" variant="ghost" icon="player-play" aria-label={`Resume ${name}`} onClick={resume}>Resume</Button>
          : <Button size="sm" variant="ghost" icon="player-pause" aria-label={`Pause ${name}`} onClick={() => show("pauseProvider", { id })}>Pause</Button>}
      </header>
      <Collapsible.Panel keepMounted>
        <Table caption={`${name} accounts`} columns={COLUMNS} rows={rows} onRow={open} />
        <p className="tw:m-0 tw:border-0 tw:border-t tw:border-solid tw:border-border tw:px-4 tw:py-3 tw:text-xs tw:text-muted-foreground">Last hour: {((stats.error_rate_1h || 0) * 100).toFixed(1)}% errors, {stats.slow_1h || 0} slow {stats.slow_1h === 1 ? "request" : "requests"}</p>
      </Collapsible.Panel>
    </Collapsible.Root>
  );
}

const Empty = ({ icon, title, children }) => <div className="empty"><Icon name={icon} className="tw:size-6" /><h3>{title}</h3><p>{children}</p></div>;

const GIFT_COLUMNS = [
  { label: "From", value: (g) => `${g.giver.name} ${g.account.label} ${g.group.name}`, render: (g) => <div className="cell-main"><span>{g.giver.name}</span><small>{g.account.label} · {g.group.name}</small></div> },
  { label: "To", value: (g) => g.receiver.name, render: (g) => <div className="cell-main"><span>{g.receiver.name}</span></div> },
  { label: "Amount", filter: "number", value: (g) => Number(g.amount), render: (g) => <><span className="tnum">{g.unit === "usd" ? `$${g.amount}` : `${g.amount}%`}</span> <span className={MUTED}>{g.unit === "usd" ? "per 7 days" : "of every window"}</span></> },
  { label: "Action", right: true, render: (g) => <Button size="sm" variant="ghost-danger" onClick={() => show("endGift", { id: g.id })}>End gift</Button> },
];

export function AccountsPage() {
  const f = S.pool;
  const rows = ACCOUNTS.filter((a) => (f.group === "all" || a.group === f.group || a.shared) && (f.provider === "all" || a.provider === f.provider)
    && (f.status === "all" || (f.status === "signed_out" ? a.signedOut : a.status === f.status && !a.signedOut)));
  const gifts = GIFTS.filter((g) => f.group === "all" || g.group.name === f.group);
  const providers = Object.keys(PROVIDERS).filter((p) => rows.some((a) => a.provider === p));
  const all = (closed) => { S.provClosed = new Set(closed ? Object.keys(PROVIDERS) : []); bump(); };
  return (
    <>
      <div className="page-head"><div><h1>Accounts</h1><p>Every connected account, by provider.</p></div>
        <Button variant="default" icon="plus" onClick={() => show("addShared")}>Add shared provider</Button></div>
      <div className="tw:mb-4 tw:flex tw:flex-wrap tw:gap-3 tw:max-sm:grid tw:max-sm:grid-cols-2">
        <Filter id="group" label="Group" options={[["all", "All groups"], ...GROUPS.map((g) => [g.name, g.name])]} />
        <Filter id="provider" label="Provider" options={[["all", "All providers"], ...Object.entries(PROVIDERS).map(([id, p]) => [id, p.name])]} />
        <Filter id="status" label="Status" options={STATUSES.filter(([v]) => v !== "signed_out" || f.status === v || signedOut().length)} />
      </div>
      {providers.length ? <>
        <div className="tw:mb-2 tw:flex tw:items-center tw:justify-between"><p className={cn(MUTED, "tw:m-0")}>{rows.length} {rows.length === 1 ? "account" : "accounts"}</p>
          <div className="tw:flex tw:gap-1"><Button size="sm" variant="ghost" onClick={() => all(false)}>Expand all</Button><Button size="sm" variant="ghost" onClick={() => all(true)}>Collapse all</Button></div></div>
        <div className="tw:flex tw:flex-col tw:gap-6">{providers.map((p) => <Provider key={p} id={p} rows={rows.filter((a) => a.provider === p)} />)}</div>
      </> : <Empty icon="filter" title={ACCOUNTS.length ? "No account matches" : "No accounts yet"}>{ACCOUNTS.length ? "Clear a filter to see more." : "People connect their accounts in the desktop app."}</Empty>}
      <section className="panel tw:mt-6" aria-labelledby="gifts-h">
        <header className="panel-head"><div><h3 id="gifts-h">Gifts</h3><div className="panel-sub">Tokens one person gives another from their account.</div></div></header>
        {gifts.length ? <Table caption="Gifts" columns={GIFT_COLUMNS} rows={gifts} /> : <Empty icon="share" title="No gifts">Nobody is giving tokens right now.</Empty>}
      </section>
    </>
  );
}
