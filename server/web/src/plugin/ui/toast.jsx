// shadcn/ui Toast (registry base-nova/toast) on Base UI: stacks, pauses while hovered or focused, swipes away, is announced.
import { Toast as Base } from "@base-ui/react/toast";
import { cn } from "./cn.js";
import { Button } from "./button.jsx";
import { Icon } from "./icon.jsx";

export const manager = Base.createToastManager();
const ICONS = { success: "circle-check", warning: "alert-triangle", error: "alert-circle" };
const ROOT = cn(
    "tw:pointer-events-auto tw:absolute tw:right-0 tw:bottom-0 tw:z-[calc(1000-var(--toast-index))] tw:w-full tw:origin-bottom tw:rounded-lg tw:border tw:border-solid tw:border-input tw:bg-surface tw:text-foreground tw:shadow-lg tw:will-change-transform tw:select-none tw:focus-visible:outline-2 tw:focus-visible:outline-ring",
    "tw:[--gap:0.75rem] tw:[--height:var(--toast-frontmost-height,var(--toast-height))] tw:[--offset-y:calc(var(--toast-offset-y)*-1+calc(var(--toast-index)*var(--gap)*-1)+var(--toast-swipe-movement-y))] tw:[--peek:0.75rem] tw:[--scale:calc(max(0,1-(var(--toast-index)*0.1)))] tw:[--shrink:calc(1-var(--scale))]",
    "tw:h-(--height) tw:[transform:translateX(var(--toast-swipe-movement-x))_translateY(calc(var(--toast-swipe-movement-y)-(var(--toast-index)*var(--peek))-(var(--shrink)*var(--height))))_scale(var(--scale))] tw:[transition:transform_500ms_cubic-bezier(0.22,1,0.36,1),opacity_500ms,height_150ms]",
    "tw:after:absolute tw:after:top-full tw:after:left-0 tw:after:h-[calc(var(--gap)+1px)] tw:after:w-full tw:after:content-['']",
    "tw:data-expanded:h-(--toast-height) tw:data-expanded:[transform:translateX(var(--toast-swipe-movement-x))_translateY(var(--offset-y))]",
    "tw:data-limited:opacity-0 tw:data-starting-style:[transform:translateY(150%)]",
    "tw:[&[data-ending-style]:not([data-limited]):not([data-swipe-direction])]:[transform:translateY(150%)]",
    "tw:data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]",
    "tw:data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]",
    "tw:data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]",
    "tw:data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]",
    "tw:data-expanded:data-ending-style:data-[swipe-direction=down]:[transform:translateY(calc(var(--toast-swipe-movement-y)+150%))]",
    "tw:data-expanded:data-ending-style:data-[swipe-direction=left]:[transform:translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--offset-y))]",
    "tw:data-expanded:data-ending-style:data-[swipe-direction=right]:[transform:translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--offset-y))]",
    "tw:data-expanded:data-ending-style:data-[swipe-direction=up]:[transform:translateY(calc(var(--toast-swipe-movement-y)-150%))]",
);

const List = () => Base.useToastManager().toasts.map((t) => (
  <Base.Root key={t.id} toast={t} data-slot="toast" className={ROOT}>
    <Base.Content data-slot="toast-content" className="tw:flex tw:h-full tw:items-center tw:gap-3 tw:overflow-hidden tw:p-4 tw:transition-opacity tw:duration-250 tw:data-behind:opacity-0 tw:data-expanded:opacity-100">
      <Icon name={ICONS[t.type] || "info-circle"} className={t.type === "error" && "tw:text-destructive"} />
      <div className="tw:flex tw:min-w-0 tw:flex-1 tw:flex-col tw:gap-1">
        <Base.Title data-slot="toast-title" className="tw:m-0 tw:text-sm tw:font-medium tw:wrap-anywhere" />
        <Base.Description data-slot="toast-description" className="tw:m-0 tw:text-sm tw:text-muted-foreground tw:wrap-anywhere" />
      </div>
      <Base.Action data-slot="toast-action" render={<Button size="sm" />} />
      <Base.Close render={<Button variant="ghost" size="icon" icon="x" aria-label="Close" />} />
    </Base.Content>
  </Base.Root>
));

/** Bottom right of what shows: LiteLLM's frame can be taller (--vis-h). */
export const Toaster = () => (
  <Base.Provider toastManager={manager}>
    <Base.Portal>
      <Base.Viewport data-slot="toast-viewport" className="tw:pointer-events-none tw:fixed tw:inset-x-4 tw:bottom-[calc(100dvh-var(--vis-h)+1rem)] tw:z-(--z-toast) tw:mx-auto tw:w-auto tw:max-w-96 tw:outline-none tw:sm:right-4 tw:sm:left-auto tw:sm:mx-0 tw:sm:w-full"><List /></Base.Viewport>
    </Base.Portal>
  </Base.Provider>
);
