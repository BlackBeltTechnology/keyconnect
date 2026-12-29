// A shared sign-in at the provider (design D30, D32): the one dialog of lib/sign-in.jsx on the plugin's routes.
import { useEffect, useRef, useState } from "react";
import { SignInDialog } from "../../lib/sign-in.jsx";
import { api } from "../api.js";
import { message } from "../ctx.js";
import { toast } from "../kit.js";
import { ACCOUNTS, PROVIDERS } from "../store.js";
import { Dialog } from "../ui/dialog.jsx";
import { Alert } from "../ui/display.jsx";
import { close, save } from "./state.js";

const calls = { status: api.sharedLogin, redirect: api.sharedRedirect, cancel: api.cancelShared };

export const SignIn = ({ started, name, title, done }) => (
  <SignInDialog login={started} name={name} title={title} calls={calls} onClose={close} onDone={async (r) => { await save(async () => r); close(); toast(done); }} />
);

/** "Sign in again" on a shared sign-in: name, caps and usage stay. */
export function SignInAgainDialog({ id }) {
  const [started, setStarted] = useState(null), [error, setError] = useState("");
  const asked = useRef(false);
  const account = useRef(ACCOUNTS.find((a) => a.id === id)).current, name = PROVIDERS[account.provider]?.name || account.provider;
  useEffect(() => { if (asked.current) return; asked.current = true; api.relogin(id).then(setStarted).catch((e) => setError(message(e))); }, [id]);
  const title = `Sign in again to ${name}`;
  if (started) return <SignIn started={started} name={name} title={title} done={`${account.name} works again for every group.`} />;
  return <Dialog title={title} onClose={close}>{error ? <Alert tone="danger">{error}</Alert> : <p role="status" className="muted">Loading…</p>}</Dialog>;
}
