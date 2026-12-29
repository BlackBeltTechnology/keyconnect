// The one provider sign-in dialog of the plugin and the web client (design D30, D32; ui-contract.md "Provider sign-in"):
// a code to enter at the provider, or the desktop app that catches the provider's callback. A page can't tell whether the
// app is installed, so pasting the address stays one click away. The page asks the server for the result by itself.
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { Button } from "../plugin/ui/button.jsx";
import { Dialog } from "../plugin/ui/dialog.jsx";
import { Alert } from "../plugin/ui/display.jsx";
import { Field } from "../plugin/ui/field.jsx";
import { Icon } from "../plugin/ui/icon.jsx";
import "../plugin/ui.css";

const FAILED = "The sign-in did not work. Start again.";
const NO_PAGE = "The provider sent no safe sign-in page. Cancel and try again later.";
const APP_POLL_S = 2;
const say = (e) => (e?.status && e.status < 500 && e.message && !/^HTTP/.test(e.message) ? e.message : FAILED);

function CopyCode({ code }) {
  const [label, setLabel] = useState("Copy");
  return <div className="copyable copy-wrap"><code tabIndex={0} className="secret">{code}</code>
    <Button size="sm" onClick={() => navigator.clipboard.writeText(code).then(() => setLabel("Copied"), () => setLabel("Could not copy"))}>{label}</Button></div>;
}

/** `login`: the server's answer to the start. `calls`: { status, redirect, cancel } of that login. `onDone(status)` once it
 * is connected, `onClose()` after Cancel, which also ends the login on the server. */
export function SignInDialog({ login, name, title, calls, onDone, onClose }) {
  const [how, setHow] = useState(login.kind === "device" ? "device" : "app");
  const [error, setError] = useState(""), [url, setUrl] = useState(""), [busy, setBusy] = useState(false), [ended, setEnded] = useState(false);
  const over = useRef(false);

  const settle = (r) => { // a login is used once: anything but "pending" is its end
    if (over.current || r.status === "pending") return;
    over.current = true;
    if (r.status === "done") onDone(r);
    else { setEnded(true); setError(r.message || FAILED); }
  };
  useEffect(() => {
    let timer, live = true;
    const next = () => { timer = setTimeout(poll, (login.interval_s || APP_POLL_S) * 1000); };
    const poll = async () => {
      try { const r = await calls.status(login.login_id); if (live) settle(r); } catch (e) { if (live && e.status === 404) settle({ status: "failed" }); } // a short outage: ask again
      if (live && !over.current) next();
    };
    next();
    return () => { live = false; clearTimeout(timer); };
  }, [login.login_id]);

  const cancel = () => { if (!over.current) { over.current = true; calls.cancel(login.login_id).catch(() => {}); } onClose(); };
  const connect = async (e) => {
    e.preventDefault();
    if (!url.trim()) { setError("Paste the address first."); return; }
    setBusy(true); setError("");
    try { settle(await calls.redirect(login.login_id, url.trim())); } catch (err) { if (!over.current) setError(say(err)); } finally { setBusy(false); }
  };

  const paste = <Button size="sm" variant="ghost" onClick={() => setHow("paste")}>Paste the address instead</Button>;
  const frame = (children, primary) => <Dialog title={title} onClose={cancel} foot={<><Button variant="ghost" onClick={cancel}>{ended ? "Close" : "Cancel"}</Button>{!ended && primary}</>}>{children}</Dialog>;
  if (ended) return frame(<Alert tone="danger">{error}</Alert>);
  if (!(login.kind === "device" ? login.verification_uri : login.authorize_url)) return frame(<Alert tone="danger">{NO_PAGE}</Alert>);
  if (how === "device") return frame(<>
    <p className="tw:m-0">Open the sign-in page and enter this code.</p>
    <CopyCode code={login.user_code} />
    <Button size="block" variant="default" icon="external-link" href={login.verification_uri}>Open the sign-in page</Button>
    <p className="tw:m-0 tw:text-sm tw:text-muted-foreground" role="status">This window continues by itself.</p></>);
  if (how === "app") return frame(<>
    <div className="signin-app">
      {/* _top: a frame may not open an app link when the page around it has a frame-src policy */}
      <Button size="block" variant="default" icon="external-link" href={login.app_url} target="_top" onClick={() => setHow("wait")}>Continue with {name}</Button>
      <p className="tw:m-0 tw:text-sm tw:text-muted-foreground">Opens through the KeyConnect app.</p></div>
    <p className="signin-alt">App not installed? {paste}</p></>);
  if (how === "wait") return frame(<>
    <div className="signin-wait" role="status"><Icon name="hourglass" className="icon" /><div><b>Finish in your browser</b><p className="tw:m-0 tw:text-sm tw:text-muted-foreground">This window continues by itself.</p></div></div>
    <p className="signin-alt">Nothing opened? {paste}</p></>);
  return frame(<>
    <ol className="tw:m-0 tw:flex tw:flex-col tw:gap-3 tw:pl-5 tw:text-md"><li><Button size="sm" icon="external-link" href={login.authorize_url}>Open {name}</Button> and sign in.</li><li>The last page does not load. Copy its address.</li></ol>
    <form id="signin-form" noValidate onSubmit={connect}><Field id="signin-url" label="Address of the last page" placeholder="http://localhost/callback?code=…" error={error} value={url} onChange={(e) => setUrl(e.target.value)} /></form></>,
  <Button variant="default" type="submit" form="signin-form" disabled={busy}>Connect</Button>);
}

let root;
/** The dialog on a page that is not in React; props as `SignInDialog`. Closes itself before `onDone` and `onClose`. */
export function open({ onDone, onClose, ...props }) {
  root ??= createRoot(document.createElement("div"));
  const then = (fn) => (r) => { flushSync(() => root.render(null)); fn?.(r); }; // gone before the next dialog opens
  root.render(<CSPProvider disableStyleElements><SignInDialog key={props.login.login_id} {...props} onDone={then(onDone)} onClose={then(onClose)} /></CSPProvider>);
}
