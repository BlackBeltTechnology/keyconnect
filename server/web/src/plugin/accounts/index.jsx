// The React part of the plugin (design D33, trial of shadcn/ui on Base UI): one root that draws the
// frame (shell/shell.jsx), the Accounts page into its `[data-island]` place (kit.js), and the dialogs over any page.
import { createRoot } from "react-dom/client";
import { createPortal, flushSync } from "react-dom";
import { CSPProvider } from "@base-ui/react/csp-provider";
import { S } from "../ctx.js";
import { island } from "../kit.js";
import { AddShared } from "./add-shared.jsx";
import { AccountSheet, DisconnectAccount, EndGift, PauseAccount, PauseProvider } from "./dialogs.jsx";
import { AccountsPage } from "./page.jsx";
import { SignInAgainDialog } from "./sign-in.jsx";
import { Shell } from "../shell/shell.jsx";
import { bump, ui, useStore, watchAccounts } from "./state.js";

const DIALOGS = { account: AccountSheet, addShared: AddShared, relogin: SignInAgainDialog, pause: PauseAccount, disconnect: DisconnectAccount, pauseProvider: PauseProvider, endGift: EndGift };

function App() {
  useStore();
  const Open = ui.open && DIALOGS[ui.open.kind];
  return (
    <CSPProvider disableStyleElements>
      {S.ready && S.tab === "pool" && createPortal(<AccountsPage />, island("accounts"))}
      <Shell />
      {Open && <Open key={`${ui.open.kind}-${ui.open.id || ""}`} {...ui.open} />}
    </CSPProvider>
  );
}

export function mountAccounts() {
  flushSync(() => createRoot(document.getElementById("app")).render(<App />)); // #main exists before the first page is drawn
  watchAccounts();
  return bump;
}
