// A sign-in at the provider (design D30, D32): a code to enter there, or the address of the last page. Until the desktop
// app takes the callback (task 8.22) the address is pasted. Closing an unfinished sign-in cancels it on the server.
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { message } from "../ctx.js";
import { toast } from "../kit.js";
import { ACCOUNTS, PROVIDERS } from "../store.js";
import { Button } from "../ui/button.jsx";
import { Dialog } from "../ui/dialog.jsx";
import { Alert } from "../ui/display.jsx";
import { Field } from "../ui/field.jsx";
import { close, save } from "./state.js";

const FAILED = "The sign-in did not work. Start again.";

export function SignIn({ started: st, name, title, done }) {
  const [error, setError] = useState(""), [url, setUrl] = useState(""), [busy, setBusy] = useState(false), [ended, setEnded] = useState(false);
  const finished = useRef(false);

  const settle = async (r) => { // true when nothing more is to do here
    if (r.status === "done") { finished.current = true; await save(async () => r); close(); toast(done); return true; }
    if (r.status === "pending") return false;
    setError(r.message || FAILED);
    return true;
  };
  useEffect(() => {
    if (st.kind !== "device") return undefined;
    let timer, live = true;
    const poll = async () => {
      try { if (await settle(await api.sharedLogin(st.login_id))) { if (live && !finished.current) { finished.current = true; setEnded(true); } return; } } catch (e) { if (e.status === 404) { setEnded(true); setError(FAILED); return; } } // a short outage: ask again
      if (live) timer = setTimeout(poll, st.interval_s * 1000);
    };
    timer = setTimeout(poll, st.interval_s * 1000);
    return () => { live = false; clearTimeout(timer); };
  }, [st.login_id]);

  const cancel = () => { if (!finished.current) api.cancelShared(st.login_id).catch(() => {}); close(); };
  const connect = async (e) => {
    e.preventDefault();
    if (!url.trim()) { setError("Paste the address first."); return; }
    setBusy(true); setError("");
    try { await settle(await api.sharedRedirect(st.login_id, url.trim())); } catch (err) { setError(message(err)); } finally { setBusy(false); }
  };

  if (st.kind === "device") return (
    <Dialog title={title} onClose={cancel} foot={<Button variant="ghost" onClick={cancel}>{ended ? "Close" : "Cancel"}</Button>}>
      {ended ? <Alert tone="danger">{error}</Alert> : <>
        <p className="tw:m-0">Open the sign-in page and enter this code.</p>
        <div className="copyable copy-wrap"><code tabIndex={0} className="secret">{st.user_code}</code>
          <Button size="sm" onClick={() => navigator.clipboard.writeText(st.user_code).then(() => toast("Copied."), () => toast("Could not copy.", "warn"))}>Copy</Button></div>
        <Button size="block" variant="default" icon="external-link" href={st.verification_uri}>Open the sign-in page</Button>
        <p className="tw:m-0 tw:text-sm tw:text-muted-foreground" role="status">This window continues by itself.</p></>}
    </Dialog>
  );
  return (
    <Dialog title={title} onClose={cancel} foot={<><Button variant="ghost" onClick={cancel}>Cancel</Button><Button variant="default" type="submit" form="signin-form" disabled={busy}>Connect</Button></>}>
      <ol className="tw:m-0 tw:flex tw:flex-col tw:gap-3 tw:pl-5 tw:text-md"><li><Button size="sm" icon="external-link" href={st.authorize_url}>Open {name}</Button> and sign in.</li><li>The last page does not load. Copy its address.</li></ol>
      <form id="signin-form" noValidate onSubmit={connect}><Field id="signin-url" label="Address of the last page" placeholder="http://localhost/callback?code=…" error={error} value={url} onChange={(e) => setUrl(e.target.value)} /></form>
    </Dialog>
  );
}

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
