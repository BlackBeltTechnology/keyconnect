# KeyConnect UI contract

Single source of truth for cross-screen consistency. Every value references a token in
`openspec/changes/archive/2026-11-20-build-keyconnect-gateway/mockups/app/styles/tokens.css` (moves to the live app's
theme layer on promote). No raw colour or size literals outside the token file.

Design Read: `native utility app · developers and team admins · calm, small, glanceable · VARIANCE 2 / MOTION 2 / DENSITY 5`

Two surfaces, one token set:
- **Desktop app** (`mockups/app/`, everyone, where the work happens): one 400 px window (Tauri) plus tray and system notifications. Screens: Setup (Server, Sign in, Notifications, Background), Accounts, Asks, Settings. No admin screen and no admin role chip (design D17); the app is the same for members and admins. Linux without a secret service keeps tokens in memory only and asks to sign in at each start, with a notice. Secondary detail opens as a bottom sheet inside the window. Density 5.
- **Web client** (`mockups/web/`): everything after Keycloak sign-in; no sign-in form, no public page. `/` opens the metrics overview. Paths: `/metrics…`, `/api-access`, `/download`. Sidebar: API access (`/api-access`: base URL, keys, copy-only tool snippets; revoke toast "stops working within a minute"), Desktop app (`/download`: OS switch, default download per OS (macOS universal .dmg; Windows x64 with an ARM64 link; Linux AppImage x64 with every format and ARM64 listed), Open in app, server address, all installers with a per-format update note (macOS, Windows, AppImage update automatically; .deb/.rpm show "Update available" and are downloaded here), a "Verify your download" block with SHA256SUMS, the GPG key fingerprint and one verify command), a Metrics section (`/metrics`, `/metrics/cost`, `/metrics/performance`, `/metrics/reliability`, `/metrics/accounts`, `/metrics/people`: Overview, Cost and tokens, Performance, Reliability, Accounts, People). Account menu (sidebar footer): name, role, Sign out, "Signed-in devices" (modal: device label, last active, location/IP, Revoke per device). No admin pages or admin links; admins use the LiteLLM admin site at its own URL. Metrics are served by keyconnect-api from KeyConnect's own request table; there is no Grafana or Prometheus and no "Open full metrics" link. Every metrics tab starts with the shared header: scope segmented Me / My group (admins: All groups + group filter; an admin with no group sees "You have no group" for Me and My group), time range, refresh. Sharing quick actions stay in the desktop app; the web client shows only the count of open asks with "Answer in the desktop app" (`asksNote`). Density 7.
- **Keycloak login theme** (`mockups/web/#/keycloak`, served by Keycloak under `/auth`): split screen, brand panel (headline, short description, real app screenshot, animated quota-bar background in owner/grant/group colours, fading out before the text) | sign-in form (labels above fields, inline error summary with focus moved to the first bad field, OTP step, optional GitHub / SSO); stacks on mobile; theme toggle top right.

## Themes
`dark` (default), `light`, `contrast` (high-contrast dark). Each theme defines the same token set.
Every screen must pass WCAG 2.2 AA (axe) in all three.

## Tokens
- **Neutrals** (cool zinc, one temperature): `--bg`, `--surface`, `--surface-2`, `--surface-3`, `--border`, `--border-strong`, `--text`, `--text-muted`, `--text-faint`.
- **Accent** (single, amber): `--accent`, `--accent-hover`, `--accent-fg`, `--accent-soft`, `--focus`.
- **Status**: `--ok`, `--warn`, `--danger`, `--info`, each with `-soft`. Status is never shown by colour alone (icon + text).
- **Data-viz** (charts only): `--viz-1` … `--viz-6`, `--viz-grid`.
- **Type**: `--font-sans` Geist, `--font-mono` Geist Mono (all numbers, ids, code). Scale `--text-xs` … `--text-3xl`.
- **Space**: 4px grid `--space-1` … `--space-12`. **Radius**: one soft scale `--radius-sm|md|lg|full`.
- **Layers** (only allowed z-index values): `--z-base`, `--z-sticky`, `--z-dropdown`, `--z-overlay`, `--z-modal`, `--z-toast`.
- **Motion**: `--dur-fast`, `--dur-normal`, `--ease`; only `transform`/`opacity` animate ; ambient background motion is slow (4 to 60 s loops), decorative, `aria-hidden`, and fully off under `prefers-reduced-motion`.

## Component inventory (one component each on promote)
### Desktop app
Source: `mockups/app/js/app.js` + `styles/app.css`.
`Icon` (Tabler sprite) · `Button` (default, primary, ghost; sm; icon-only needs title) · `Badge` (neutral, ok, warn, danger, accent; icon + text) ·
`AppHead` (mark or back, title, settings) · `Tabs` (Accounts / Asks with count) · `Section` (small muted heading + action) · `Card` / `Row` (logo, title, sub, trailing value or action) ·
`SplitBar` (owner/grant/public segments + its own key) · `MyShareBar` (your use of your share; warn ≥75%, danger ≥90%) · `RangeField` (label, live value, hint) ·
`Segmented` · `Switch` · `Input` / `Textarea` / `Select` (label above) · `Sheet` (bottom sheet dialog, Esc closes) · `Toast` · `Empty` (one CTA) · `Footer status` (connection + server address) ·
`OsNotification` (system notification content: who, what, "Yes, give N%" / Open / Later; when less than 5% is left to give it shows "Not enough room left to give" instead of the Yes button).

### Web frontend
Source: `mockups/web/js/components/ui.js`. `Panel`, `Stat`/`StatPanel`, `QuotaBar` + `quotaKey` (owner/grant/public, "Others stop here" limit marker), `Table`, `Tabs`, `Segmented`, `Field`/`Input`/`Select`/`Toggle`, `Alert`, `EmptyState`/`ErrorState`/`SkeletonPanels`, `KV`, `Copyable`, `PageHead`, `Modal`, `Drawer`, `Steps`, `TimeRange`, `Status`, `PlanBadge`, `Avatar`, `ProviderLogo`; charts `Chart` (uPlot), `Gauge`, `Scatter`, `BarList`.

## Invariants
- Label above every field; never placeholder-as-label (NN/g forms).
- One primary action per view or dialog (Von Restorff); destructive actions use `danger` and a confirm dialog that names the outcome.
- Every list has an empty state with one next step; the app shows connection state in the footer.
- Numbers use tabular figures; the headline number on a row is right-aligned (free % or left %).
- Quota split from the theme palette: owner `--quota-owner` = `--viz-1` (brand amber), named grants `--quota-grant` = `--viz-2` (teal), public `--quota-public` (warm stone neutral). No green beside blue, no off-theme hues. Every split bar carries its own direct-labelled key (`quotaKey`); no detached legends. 2px `--surface` gap between segments. Plan badges are neutral.
- No em dashes in visible text.
- The "All groups" metrics scope renders only for the `keyconnect-admin` role. People, groups and roles are KeyConnect records (change `keyconnect-owns-membership`): realm admins manage them in the LiteLLM admin plugin, group admins manage their own group in the web client. Keycloak only signs people in.
- Default states are quiet text (a `--ok` dot + "Active"/"Healthy", plain "Member"); badges mark exceptions only (Paused, Issue, Refused, roles above member). Row actions are borderless text, red (`--danger`) when destructive, flush with the column edge.
- Tables: header `--text-xs` uppercase medium; primary cell medium; row dividers lighter than the card edge. Below 640px every table restacks into label/value rows (row action on the first line, empty and default rows hidden); no horizontal scrolling of data tables.
- Toolbars: Search first and flexible, selects fixed width, count beside them; on phones the fields pair in a two-column grid.
- Inputs, selects and toggle-chip off states use `--border-strong` (3:1). In dark, cards and panels sit on `--surface-2` above the page. One radius scale: chips use `--radius-md`.
- Data pages cap at 1120px, settings pages at 760px, so actions stay near their rows.
- Stacked panels: `--space-6` between a panel and the panel stacked under it (also rows of a panel grid), `--space-4` between a panel and the text under it (a note, never a utility class that is not defined). Health rows are at least 56px tall like other table rows, their parts `--space-4` apart. Checked at 375/768/1440 px, light and dark, on every admin and My group page (`tests/e2e/admin-invariants.ts` `expectPanelGaps`, `expectHealthRows`).
- Groups are isolated tenants. Member-facing screens show only the viewer's group and name it ("Everyone in platform may use", "Other accounts in platform"). The quota segment `public` is labelled "Group". No visibility controls and no group grants anywhere; only admins' "All groups" metrics scope spans groups.
- Gifts fit inside the owner's limit: the answer slider's max is min(biggest gift, limit minus gifts already given) and the hint states it; under 5% room the Yes button is disabled with "Not enough room left to give". The owner's limit slider runs from max(10, sum of gifts) to the group's highest limit.

## Plain-language sharing copy
- Say "tokens", never quota, ceiling, grant, reserve or pool. Fixed phrases: "Don't let others go over N%", "The other M% are always yours", "Give away what I won't use", "Ask {name}", "{name} asks: can I get N% of your {account} every week?", "Yes, give N%" / "No thanks", "{name} gives you N% every week", "Your queue", "{name} said yes … It's number N in your queue", "New tokens in {time}".
- Every slider has a live sentence under it saying what it means for the user.

## Admin
- No admin pages and no links to the LiteLLM admin site from the web client or desktop app (design D17). Admins are read-only in KeyConnect: their only extra is the "All groups" metrics scope. They open the LiteLLM admin site at its own URL (`gateway.<domain>`). Group sharing rules live in KeyConnect and are set by realm admins in the LiteLLM admin plugin's Groups page.

## Theme default
- Default preference is `system`: `prefers-color-scheme` picks light or dark, `prefers-contrast: more` picks high contrast, and the page follows live OS changes. Choices: System, Light, Dark, High contrast (web: one cycling button whose label names the current and next theme; desktop: Settings segmented control).
