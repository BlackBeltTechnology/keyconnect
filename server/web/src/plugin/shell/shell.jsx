// The frame of every plugin page: shadcn/ui Sidebar, the page (#main), the signed-out notification and the toasts. Pages
// that are not in React yet are drawn into #main by kit.js.
import { S } from "../ctx.js";
import { ME } from "../store.js";
import { Notices } from "../accounts/notices.jsx";
import { signedOut } from "../accounts/state.js";
import { Icon } from "../ui/icon.jsx";
import { Toaster } from "../ui/toast.jsx";
import { Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel, SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuBadge, SidebarMenuButton,
  SidebarMenuItem, SidebarProvider, SidebarTrigger, useSidebar } from "../ui/sidebar.jsx";

const NAV = [
  ["Setup", [["groups", "Groups", "users-group"], ["models", "Models", "list-details"], ["pool", "Accounts", "server"]]],
  ["People and access", [["people", "People", "users"], ["keys", "Keys", "key"]]],
  ["Operations", [["requests", "Requests", "route"], ["health", "Health", "activity"], ["audit", "Audit log", "history"]]],
];

const Brand = () => <div className="brand tw:m-0"><span className="brand-mark" aria-hidden="true"><Icon name="key" /></span>KeyConnect</div>;

function SignedOutCount() {
  const n = signedOut().length;
  return n ? <SidebarMenuBadge title="Signed out">{n > 99 ? "99+" : n}<span className="sr-only"> signed out</span></SidebarMenuBadge> : null;
}

const WHO = {
  ok: (a) => ["shield-check", "tw:text-success", <b key="b">{a.user}</b>, `Signed in through LiteLLM as ${a.user}`],
  bad: (a) => ["alert-triangle", "tw:text-warning", "Not signed in", a.reason],
  waiting: () => ["hourglass", "", "Signing in", "waiting for LiteLLM"],
  standalone: () => ["info-circle", "", "Standalone preview", "no LiteLLM sign-in"],
};
function Identity() {
  const [icon, tone, name, detail] = (WHO[S.auth.state] || WHO.standalone)(S.auth);
  return <div className="pl-ident"><Icon name={icon} className={tone} /><span>{name}<small>{detail}</small></span></div>;
}

function Nav() {
  const { setOpenMobile } = useSidebar(), close = () => setOpenMobile(false);
  return (
    <Sidebar label="KeyConnect">
      <SidebarHeader><Brand /></SidebarHeader>
      <SidebarContent>{NAV.map(([title, items]) => (
        <SidebarGroup key={title}><SidebarGroupLabel>{title}</SidebarGroupLabel>
          <SidebarMenu>{items.map(([id, label, icon]) => (
            <SidebarMenuItem key={id}><SidebarMenuButton isActive={S.tab === id} data-action="tab" data-value={id} onClick={close}><Icon name={icon} />{label}{id === "pool" && <SignedOutCount />}</SidebarMenuButton></SidebarMenuItem>))}
            {title === "Operations" && <SidebarMenuItem><SidebarMenuButton href={`${ME.web || ""}/metrics?scope=all`} target="_blank" rel="noopener" data-usage=""><Icon name="chart-bar" />Usage<span className="sr-only"> (opens the web client in a new tab)</span><Icon name="external-link" className="nav-ext tw:ml-auto" /></SidebarMenuButton></SidebarMenuItem>}
          </SidebarMenu></SidebarGroup>))}</SidebarContent>
      <SidebarFooter><Identity /></SidebarFooter>
    </Sidebar>
  );
}

function PhoneBar() {
  return useSidebar().isMobile && <header className="tw:flex tw:shrink-0 tw:items-center tw:gap-2 tw:border-0 tw:border-b tw:border-solid tw:border-border tw:bg-surface tw:px-2 tw:py-1"><SidebarTrigger /><Brand /><SignedOutCount /></header>;
}

export const Shell = () => (
  <SidebarProvider className="pl-shell">
    <Nav />
    <PhoneBar />
    <SidebarInset id="main" className="pl-body" />
    <Notices />
    <Toaster />
  </SidebarProvider>
);
