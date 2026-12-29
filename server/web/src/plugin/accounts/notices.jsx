// The toast when shared sign-ins ended (design D30), once per page load and account, on every page: one for all of them.
// It leaves by itself like any toast; the red count in the sidebar and the red row stay until someone signs in again.
import { useEffect } from "react";
import { S } from "../ctx.js";
import { manager } from "../ui/toast.jsx";
import { goToAccounts, show, signedOut } from "./state.js";

const ID = "signed-out", NAMES = 3;
const told = new Set();
let shown = []; // the accounts the toast is about

const showAll = () => { manager.close(ID); signedOut().forEach((a) => S.provClosed.delete(a.provider)); goToAccounts({ status: "signed_out" }); document.getElementById("main").scrollTop = 0; };

export function Notices() {
  const out = S.ready ? signedOut() : [];
  useEffect(() => {
    const ids = out.map((a) => a.id);
    told.forEach((id) => { if (!ids.includes(id)) told.delete(id); }); // signed in again: a later end is told again
    if (shown.some((id) => !ids.includes(id))) { shown = []; manager.close(ID); }
    const fresh = out.filter((a) => !told.has(a.id)), n = fresh.length;
    if (!n) return;
    fresh.forEach((a) => told.add(a.id));
    shown = fresh.map((a) => a.id);
    const [a] = fresh, more = n > NAMES ? ` and ${n - NAMES} more` : "";
    manager.add({
      id: ID, type: "error", timeout: 10_000, onClose: () => { shown = []; },
      title: n === 1 ? `${a.name} is signed out` : `${n} shared accounts are signed out`,
      description: n === 1 ? "Groups can't use it." : `${fresh.slice(0, NAMES).map((x) => x.name).join(", ")}${more}`,
      actionProps: n === 1 ? { children: "Sign in again", "aria-label": `Sign in again to ${a.name}`, onClick: () => { manager.close(ID); show("relogin", { id: a.id }); } }
        : { children: `Show all ${n}`, onClick: showAll },
    });
  }, [out.map((a) => a.id).join()]);
  return null;
}
