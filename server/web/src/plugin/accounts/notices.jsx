// The notification on every page when shared sign-ins ended (design D30): always one card, newest first. Closing it
// keeps the red count in the sidebar and the red row until someone signs in again; a later one shows the card again.
import { useRef } from "react";
import { S } from "../ctx.js";
import { Button } from "../ui/button.jsx";
import { Icon } from "../ui/icon.jsx";
import { SignInAgain } from "./parts.jsx";
import { bump, goToAccounts, show, signedOut } from "./state.js";

const ROWS = 3;
const closed = new Set();

export function Notices() {
  const order = useRef(null); // account id -> when it came (0: signed out before the page opened)
  const out = S.ready ? signedOut() : [];
  if (S.ready) {
    order.current ??= new Map(out.map((a) => [a.id, 0]));
    const ids = new Set(out.map((a) => a.id));
    for (const id of [...order.current.keys()]) if (!ids.has(id)) { order.current.delete(id); closed.delete(id); } // signed in again
    out.forEach((a) => { if (!order.current.has(a.id)) order.current.set(a.id, Date.now()); });
  }
  const seq = (a) => order.current.get(a.id);
  const list = out.filter((a) => !closed.has(a.id)).sort((x, y) => seq(y) - seq(x)), n = list.length;
  if (!n) return null;
  const hide = () => { signedOut().forEach((a) => closed.add(a.id)); bump(); };
  const showOne = () => { S.provClosed.delete(list[0].provider); goToAccounts(); show("account", { id: list[0].id }); };
  const showAll = () => { signedOut().forEach((a) => { S.provClosed.delete(a.provider); closed.add(a.id); }); goToAccounts({ status: "signed_out" }); document.getElementById("main").scrollTop = 0; };
  return (
    <aside className="notices" aria-label="Notifications"><div className="notice" role="alert">
      <span className="notice-ic"><Icon name="alert-circle" className="tw:size-5" /></span>
      <b>{n === 1 ? `${list[0].name} is signed out` : `${n} shared accounts are signed out`}</b>
      <Button size="icon" variant="ghost" icon="x" aria-label="Dismiss" onClick={hide} />
      <p>Groups can't use {n === 1 ? "it" : "them"}.</p>
      {n === 1 ? <div className="row"><SignInAgain account={list[0]} />{S.tab !== "pool" && <Button size="sm" variant="ghost" onClick={showOne}>Show account</Button>}</div> : <>
        <ul className="notice-list">{list.slice(0, ROWS).map((a) => <li key={a.id}><span>{a.name}{seq(a) > 0 && <b className="notice-new"> New</b>}</span><SignInAgain account={a} variant="ghost" /></li>)}</ul>
        <Button size="sm" data-act="" onClick={showAll}>{n > ROWS ? `Show all ${n}` : "Show them"}</Button></>}
    </div></aside>
  );
}
