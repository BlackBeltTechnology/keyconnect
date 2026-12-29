// The account side panel and the confirmations of the Accounts page.
import { useState } from "react";
import { duration } from "../../lib/format.js";
import { api } from "../api.js";
import { toast } from "../kit.js";
import { ACCOUNTS, GIFTS, PROVIDERS, person } from "../store.js";
import { binding } from "../views.js";
import { Button } from "../ui/button.jsx";
import { Dialog, Sheet } from "../ui/dialog.jsx";
import { Alert, Details } from "../ui/display.jsx";
import { Caps } from "./caps.jsx";
import { Status, Windows } from "./parts.jsx";
import { close, isPlan, save, show, whose } from "./state.js";

/** Asks before a change; an error stays in the dialog. */
function Confirm({ title, ok, danger = true, run, done, children }) {
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setError("");
    const r = await save(run);
    if (r?.error) { setBusy(false); setError(r.error); return; }
    close();
    if (done) toast(done);
  };
  return (
    <Dialog title={title} onClose={close} foot={<><Button variant="ghost" onClick={close}>Cancel</Button><Button variant={danger ? "destructive" : "default"} disabled={busy} onClick={submit}>{ok}</Button></>}>
      <p className="tw:m-0">{children}</p>{error && <Alert tone="danger">{error}</Alert>}
    </Dialog>
  );
}

const Title = ({ children }) => <h3 className="tw:mt-2 tw:mb-0 tw:text-sm tw:font-semibold">{children}</h3>;
const Text = ({ children }) => <p className="tw:m-0 tw:text-sm tw:text-muted-foreground">{children}</p>;
const firstLimit = (a) => { const b = binding(a); return b.resetIn == null ? "none" : `${b.name}, resets in ${duration(b.resetIn)}`; };
const lower = (when) => when.replace("Today", "today");
const TRIED = ["Tried", "after own accounts and the group's spare tokens"];

function Body({ account: a, provider }) {
  const plan = a.plan.replaceAll("_", " ");
  if (a.shared && isPlan(a)) return <>
    {a.signedOut && <Alert tone="danger" title="Signed out">{provider} ended the sign-in. No group can use it until a realm admin signs in again.</Alert>}
    <Details rows={[["Status", <Status account={a} />], ["Managed by", `${a.managedBy || "no one now"}; any realm admin can sign in again`],
      ...(a.keyEnd ? [["Key", `ends ${a.keyEnd}, stored encrypted`]] : [["Sign-in", a.signedOut ? (a.renewed ? `last renewed ${lower(a.renewed)}` : "ended") : `renews by itself${a.renewed ? `, last ${lower(a.renewed)}` : ""}`]]), TRIED]} />
    <Title>Limit windows</Title><Windows account={a} /><Caps account={a} /></>;
  if (a.shared) return <>
    <Details rows={[["Status", <Status account={a} />], ["Key", `${a.keyEnd ? `ends ${a.keyEnd}, ` : ""}stored encrypted`], ["Price", a.price ? `$${a.price.in.toFixed(2)} in, $${a.price.out.toFixed(2)} out per 1M tokens` : "from the price list"],
      ["Weekly budget", `$${a.budget}, $${a.spent7d.toFixed(2)} spent`], TRIED]} />
    <Caps account={a} /></>;
  if (a.groupAccount) return <>
    <Details rows={[["Status", <Status account={a} />], ["Plan", plan], ["Belongs to", `${a.group}, as a group account`], ["Managed by", a.managedBy || "no one now"], ["Used by", `${a.group}'s spare tokens only`],
      ["Others stop at", a.limit == null ? "on / off" : `${a.limit}%`], ["Runs out first", firstLimit(a)]]} />
    <Title>Limit windows</Title><Windows account={a} />
    <Text>A group admin of {a.group} connects, renames and signs in again to group accounts in the web client (My group, Group accounts).</Text></>;
  return <>
    <Details rows={[["Status", <Status account={a} />], ["Plan", plan], ["Sharing", a.sharing ? "Group may use it" : "Owner only"], ["Others stop at", a.limit == null ? "on / off" : `${a.limit}%`], ["Runs out first", firstLimit(a)]]} />
    <Title>Limit windows</Title><Windows account={a} />
    <Title>Gifts</Title>{a.gifts.length ? a.gifts.map((g) => <Text key={g.id}>{g.toName} · {g.pct}{g.unit === "usd" ? " USD" : "%"} · approved {g.approved}</Text>) : <Text>No gifts.</Text>}
    <Title>Cooldowns and refusals</Title>{a.status === "refresh_failing" ? <Alert>Token refresh failing. Closed to others; the owner keeps being retried.</Alert> : <Text>None.</Text>}</>;
}

export function AccountSheet({ id }) {
  const a = ACCOUNTS.find((x) => x.id === id);
  if (!a) return <Sheet title="Account" onClose={close}><Text>This account is gone.</Text></Sheet>;
  const provider = PROVIDERS[a.provider]?.name || a.provider;
  const resume = async () => { const r = await save(() => api.resume(a.id)); if (r?.error) { toast(r.error, "warn"); return; } close(); toast(`${a.name} routes again.`); };
  return (
    <Sheet title={a.name} sub={[provider, a.tier !== provider && a.tier, a.shared ? "shared with all groups" : whose(a)].filter(Boolean).join(" · ")} onClose={close} foot={<>
      {a.status === "admin_disabled" ? <Button variant="default" onClick={resume}>Resume</Button> : <Button onClick={() => show("pause", { id })}>Pause for everyone</Button>}
      {(a.groupAccount || a.shared) && <Button variant="ghost-danger" onClick={() => show("disconnect", { id })}>Disconnect</Button>}
      {a.signedOut && <Button variant="default" onClick={() => show("relogin", { id })}>Sign in again</Button>}</>}>
      <Body account={a} provider={provider} />
    </Sheet>
  );
}

export function PauseAccount({ id }) {
  const a = ACCOUNTS.find((x) => x.id === id);
  if (!a) return null;
  const owner = person(a.owner).name;
  return (
    <Confirm title={`Pause ${a.name}?`} ok="Pause account" run={() => api.pause(id)}
      done={a.shared ? `${a.name} is paused for every group.` : `${a.name} is paused. ${a.groupAccount ? `${a.group}'s group admins see` : `${owner} sees`} "Paused by an admin".`}>
      {a.shared ? `No group can use ${a.name} until a realm admin resumes it. Requests go to their next choice.`
        : a.groupAccount ? `KeyConnect stops routing to ${a.group}'s group account ${a.name} at once, for everyone in ${a.group}. Its group admins see "Paused by an admin" and can't resume it.`
          : `KeyConnect stops routing to ${owner}'s ${a.name} at once, for everyone including ${owner}. The owner sees "Paused by an admin". Active gifts on it are skipped, not ended.`}
    </Confirm>
  );
}

export function DisconnectAccount({ id }) {
  const a = ACCOUNTS.find((x) => x.id === id);
  if (!a) return null;
  if (a.shared) return <Confirm title={`Disconnect ${a.name}?`} ok="Disconnect" run={() => api.disconnect(id)} done={`${a.name} is disconnected. No group uses it any more.`}>
    No group can use it any more; requests go to their next choice. KeyConnect deletes its {a.keyEnd ? "key" : "sign-in"}. To use it again, add it again and set its caps.</Confirm>;
  return <Confirm title={`Disconnect ${a.name}?`} ok="Disconnect" run={() => api.disconnect(id)} done={`${a.name} is disconnected. ${a.group}'s spare tokens no longer use it.`}>
    {a.group}'s spare tokens stop using it at once, and KeyConnect deletes its sign-in or key. A group admin of {a.group} can connect it again in the web client.</Confirm>;
}

export function PauseProvider({ id }) {
  const name = PROVIDERS[id].name, n = ACCOUNTS.filter((a) => a.provider === id).length;
  return <Confirm title={`Pause ${name} for everyone?`} ok={`Pause ${name}`} run={() => api.pauseProvider(id)}>
    KeyConnect stops sending requests to all {n} {name} {n === 1 ? "account" : "accounts"} at once and uses other providers. Ongoing conversations on them move and keep their thinking. Owners see "Paused by an admin".</Confirm>;
}

export function EndGift({ id }) {
  const g = GIFTS.find((x) => x.id === id);
  if (!g) return null;
  const giver = g.giver.name.split(" ")[0];
  return <Confirm title={`End ${giver}'s gift to ${g.receiver.name.split(" ")[0]}?`} ok="End gift" run={() => api.endGift(id)} done={`Gift to ${g.receiver.name} ended; both people are notified.`}>
    {g.receiver.name} can no longer use {g.giver.name}'s {g.account.label} through this gift. Both are notified. {giver} can give a new gift later.</Confirm>;
}
