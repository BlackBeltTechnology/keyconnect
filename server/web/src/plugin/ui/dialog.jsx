// shadcn/ui Dialog and Sheet on Base UI: focus stays inside, Escape and a click outside close, focus returns after.
import { useState } from "react";
import { Dialog as Base } from "@base-ui/react/dialog";
import { openerNow, rememberOpener } from "../../lib/dialog-focus.js";
import { cn } from "./cn.js";
import { Button } from "./button.jsx";

const POPUP = "tw:fixed tw:z-(--z-modal) tw:flex tw:flex-col tw:border-border tw:bg-surface tw:text-foreground tw:shadow-lg tw:outline-none tw:transition tw:duration-200 tw:motion-reduce:transition-none";
// --vis-h: the visible part of LiteLLM's frame, which can be taller than the window
const VISIBLE = "tw:h-(--vis-h,100vh)";

function Shell({ onClose, slot, className, title, sub, foot, children }) {
  // a dialog that replaces another one does not fade in again (nothing flashes)
  const [first] = useState(() => { const none = !document.querySelector("[data-slot=backdrop]"); if (none) rememberOpener(); return none; });
  const back = () => (document.querySelector("[data-slot=backdrop], #overlay-root [role=dialog]") ? false : openerNow()); // another one replaced it: it has the focus
  return (
    <Base.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Base.Portal>
        <Base.Backdrop data-slot="backdrop" className={cn("tw:fixed tw:inset-x-0 tw:top-0 tw:z-(--z-overlay) tw:bg-overlay", first && "tw:transition-opacity tw:duration-200 tw:data-starting-style:opacity-0", VISIBLE)} />
        <Base.Popup data-slot={slot} finalFocus={back} className={cn(POPUP, className, !first && "tw:transition-none")}>
          <header className="tw:flex tw:items-center tw:justify-between tw:gap-3 tw:border-0 tw:border-b tw:border-solid tw:border-border tw:px-5 tw:py-4">
            <div className="tw:min-w-0">
              <Base.Title className="tw:m-0 tw:text-lg tw:font-semibold tw:wrap-anywhere">{title}</Base.Title>
              {sub && <Base.Description className="tw:m-0 tw:text-sm tw:text-muted-foreground">{sub}</Base.Description>}
            </div>
            <Base.Close render={<Button variant="ghost" size="icon" icon="x" aria-label="Close" />} />
          </header>
          {children}
          {foot && <footer className="tw:flex tw:flex-wrap tw:justify-end tw:gap-2 tw:border-0 tw:border-t tw:border-solid tw:border-border tw:bg-surface tw:px-5 tw:py-4">{foot}</footer>}
        </Base.Popup>
      </Base.Portal>
    </Base.Root>
  );
}

export const Dialog = ({ wide, children, ...props }) => (
  <Shell {...props} slot="dialog" className={cn("tw:top-[calc(var(--vis-h,100vh)*0.1)] tw:left-1/2 tw:max-h-[calc(var(--vis-h,100vh)*0.84)] tw:-translate-x-1/2 tw:rounded-lg tw:border tw:data-starting-style:scale-98 tw:data-starting-style:opacity-0",
    wide ? "tw:w-[min(47.5rem,calc(100vw-2rem))]" : "tw:w-[min(35rem,calc(100vw-2rem))]")}>
    <div data-slot="dialog-body" className="tw:flex tw:min-h-0 tw:flex-1 tw:flex-col tw:gap-4 tw:overflow-y-auto tw:p-5">{children}</div>
  </Shell>
);

export const Sheet = ({ children, ...props }) => (
  <Shell {...props} slot="sheet" className={cn("tw:top-0 tw:right-0 tw:w-[min(var(--drawer-w),100vw)] tw:border-0 tw:border-l tw:border-solid tw:data-starting-style:translate-x-6 tw:data-starting-style:opacity-0", VISIBLE)}>
    <div data-slot="sheet-body" tabIndex={0} className="tw:flex tw:min-h-0 tw:flex-1 tw:flex-col tw:gap-4 tw:overflow-y-auto tw:p-5 tw:focus-visible:outline-2 tw:focus-visible:-outline-offset-2 tw:focus-visible:outline-ring">{children}</div>
  </Shell>
);
