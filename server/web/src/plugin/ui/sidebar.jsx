// shadcn/ui Sidebar (registry base-nova/sidebar) on Base UI: a fixed column from 768 px, a sheet from the left below it.
// Only the parts the plugin uses; the desktop column does not collapse. Height: --vis-h (js/plugin-boot.js) for `svh`.
import { createContext, useContext, useState, useSyncExternalStore } from "react";
import { Dialog as Sheet } from "@base-ui/react/dialog";
import { cn } from "./cn.js";
import { Button } from "./button.jsx";

const phone = matchMedia("(max-width: 767px)");
const useIsMobile = () => useSyncExternalStore((fn) => { phone.addEventListener("change", fn); return () => phone.removeEventListener("change", fn); }, () => phone.matches);

const Context = createContext(null);
export const useSidebar = () => useContext(Context);

export function SidebarProvider({ className, children, ...props }) {
  const isMobile = useIsMobile(), [openMobile, setOpenMobile] = useState(false);
  return (
    <Context.Provider value={{ isMobile, openMobile: openMobile && isMobile, setOpenMobile }}>
      <div data-slot="sidebar-wrapper" className={cn("tw:fixed tw:inset-x-0 tw:top-0 tw:flex tw:h-(--vis-h) tw:max-md:flex-col", className)} {...props}>{children}</div>
    </Context.Provider>
  );
}

export function Sidebar({ label, children }) {
  const { isMobile, openMobile, setOpenMobile } = useSidebar();
  const inner = <nav data-slot="sidebar-inner" data-sidebar="sidebar" aria-label={label} className="tw:flex tw:size-full tw:flex-col tw:bg-surface tw:text-foreground">{children}</nav>;
  if (!isMobile) return <div data-slot="sidebar" className="tw:h-full tw:w-(--sidebar-w) tw:shrink-0 tw:border-0 tw:border-r tw:border-solid tw:border-border">{inner}</div>;
  return (
    <Sheet.Root open={openMobile} onOpenChange={setOpenMobile}>
      <Sheet.Portal>
        <Sheet.Backdrop data-slot="backdrop" className="tw:fixed tw:inset-x-0 tw:top-0 tw:z-(--z-overlay) tw:h-(--vis-h) tw:bg-overlay tw:transition-opacity tw:duration-200 tw:data-ending-style:opacity-0 tw:data-starting-style:opacity-0 tw:motion-reduce:transition-none" />
        <Sheet.Popup data-slot="sidebar" data-mobile="true" className="tw:fixed tw:top-0 tw:left-0 tw:z-(--z-modal) tw:h-(--vis-h) tw:w-72 tw:max-w-[85vw] tw:shadow-lg tw:outline-none tw:transition-transform tw:duration-200 tw:data-ending-style:-translate-x-full tw:data-starting-style:-translate-x-full tw:motion-reduce:transition-none">
          <Sheet.Title className="sr-only">Pages</Sheet.Title>
          {inner}
        </Sheet.Popup>
      </Sheet.Portal>
    </Sheet.Root>
  );
}

export function SidebarTrigger(props) {
  const { setOpenMobile } = useSidebar();
  return <Button data-sidebar="trigger" data-slot="sidebar-trigger" variant="ghost" size="icon" icon="layout-sidebar" aria-label="Open menu" className="tw:size-11" onClick={() => setOpenMobile(true)} {...props} />;
}

export const SidebarInset = (props) => <main data-slot="sidebar-inset" {...props} />;
export const SidebarHeader = ({ className, ...props }) => <div data-slot="sidebar-header" data-sidebar="header" className={cn("tw:flex tw:flex-col tw:gap-2 tw:p-2", className)} {...props} />;
export const SidebarFooter = ({ className, ...props }) => <div data-slot="sidebar-footer" data-sidebar="footer" className={cn("tw:flex tw:flex-col tw:gap-2 tw:border-0 tw:border-t tw:border-solid tw:border-border tw:p-2", className)} {...props} />;
export const SidebarContent = ({ className, ...props }) => <div data-slot="sidebar-content" data-sidebar="content" className={cn("tw:flex tw:min-h-0 tw:flex-1 tw:flex-col tw:overflow-auto", className)} {...props} />;
export const SidebarGroup = ({ className, ...props }) => <div data-slot="sidebar-group" data-sidebar="group" className={cn("tw:relative tw:flex tw:w-full tw:min-w-0 tw:flex-col tw:p-2", className)} {...props} />;
export const SidebarGroupLabel = ({ className, ...props }) => <div data-slot="sidebar-group-label" data-sidebar="group-label" className={cn("tw:flex tw:h-8 tw:shrink-0 tw:items-center tw:rounded-md tw:px-2 tw:text-xs tw:font-medium tw:text-muted-foreground", className)} {...props} />;
export const SidebarMenu = ({ className, ...props }) => <ul data-slot="sidebar-menu" data-sidebar="menu" className={cn("tw:m-0 tw:flex tw:w-full tw:min-w-0 tw:list-none tw:flex-col tw:gap-1 tw:p-0", className)} {...props} />;
export const SidebarMenuItem = ({ className, ...props }) => <li data-slot="sidebar-menu-item" data-sidebar="menu-item" className={cn("tw:relative", className)} {...props} />;

/** One line of the menu; `href` renders a link. */
export function SidebarMenuButton({ isActive = false, className, ...props }) {
  const shared = { "data-slot": "sidebar-menu-button", "data-sidebar": "menu-button", "data-active": isActive || undefined, "aria-current": isActive ? "page" : undefined,
    className: cn("tw:flex tw:h-8.5 tw:w-full tw:cursor-pointer tw:items-center tw:gap-2 tw:overflow-hidden tw:rounded-md tw:border-0 tw:bg-transparent tw:px-2 tw:text-left tw:text-md tw:whitespace-nowrap tw:text-muted-foreground tw:no-underline tw:transition-colors tw:hover:bg-muted tw:hover:text-foreground tw:focus-visible:outline-2 tw:focus-visible:-outline-offset-2 tw:focus-visible:outline-ring tw:data-active:bg-primary-soft tw:data-active:text-foreground tw:data-active:[&_svg]:text-primary tw:max-md:h-11", className) };
  return props.href ? <a {...shared} {...props} /> : <button type="button" {...shared} {...props} />;
}

export const SidebarMenuBadge = ({ className, ...props }) => <span data-slot="sidebar-menu-badge" data-sidebar="menu-badge" className={cn("tw:ml-auto tw:inline-grid tw:h-5 tw:min-w-5 tw:shrink-0 tw:place-items-center tw:rounded-full tw:bg-destructive tw:px-1.5 tw:text-xs tw:leading-none tw:font-semibold tw:text-primary-foreground tw:tabular-nums", className)} {...props} />;
