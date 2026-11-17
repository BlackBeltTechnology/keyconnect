# KeyConnect UI contract

Single source of truth for cross-screen consistency. Every value references a token in
`openspec/changes/build-keyconnect-gateway/mockups/app/styles/tokens.css` (moves to the live app's
theme layer on promote). No raw colour or size literals outside the token file.

Design Read: `native utility app · developers and team admins · calm, small, glanceable · VARIANCE 2 / MOTION 2 / DENSITY 5`

Two surfaces, one token set:
- **Desktop app** (`mockups/app/`, everyone, where the work happens): one 400 px window (Tauri) plus tray and system notifications. Screens: Sign in, Accounts, Requests, Settings, Admin (role-gated). Secondary detail opens as a bottom sheet inside the window. Density 5.
- **Web client** (`mockups/web/`): everything after Keycloak sign-in; no sign-in form, no public page. `/` opens the metrics overview. Sidebar: API access (base URL, keys, copy-only tool snippets), Desktop app (OS switch, download, Open in app, server address, all installers), a Metrics section (Overview, Cost and tokens, Performance, Reliability, Accounts, People) and, for admins, the Admin section (Accounts, Sharing rules, Gateway updates, Audit log, Settings). Every metrics tab starts with the shared header: scope segmented Me / My group (admins: All groups + group filter), time range, Open full metrics. Sharing quick actions stay in the desktop app. Density 7.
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
`AppHead` (mark or back, title, settings) · `Tabs` (Accounts / Requests with count) · `Section` (small muted heading + action) · `Card` / `Row` (logo, title, sub, trailing value or action) ·
`SplitBar` (owner/grant/public segments + its own key) · `MyShareBar` (your use of your share; warn ≥75%, danger ≥90%) · `RangeField` (label, live value, hint) ·
`Segmented` · `Switch` · `Input` / `Textarea` / `Select` (label above) · `Sheet` (bottom sheet dialog, Esc closes) · `Toast` · `Empty` (one CTA) · `Footer status` (connection + tools set up) ·
`OsNotification` (system notification content: who, what, Review / Later).

### Web frontend
Source: `mockups/web/js/components/ui.js`. `Panel`, `Stat`/`StatPanel`, `QuotaBar` + `quotaKey` (owner/grant/public, reserve marker), `Table`, `Tabs`, `Segmented`, `Field`/`Input`/`Select`/`Toggle`, `Alert`, `EmptyState`/`ErrorState`/`SkeletonPanels`, `KV`, `Copyable`, `PageHead`, `Modal`, `Drawer`, `Steps`, `TimeRange`, `Status`, `PlanBadge`, `Avatar`, `ProviderLogo`; charts `Chart` (uPlot), `Gauge`, `Scatter`, `BarList`.

## Invariants
- Label above every field; never placeholder-as-label (NN/g forms).
- One primary action per view or dialog (Von Restorff); destructive actions use `danger` and a confirm dialog that names the outcome.
- Every list has an empty state with one next step; the app shows connection state in the footer.
- Numbers use tabular figures; the headline number on a row is right-aligned (free % or left %).
- Quota split from the theme palette: owner `--quota-owner` = `--viz-1` (brand amber), named grants `--quota-grant` = `--viz-2` (teal), public `--quota-public` (warm stone neutral). No green beside blue, no off-theme hues. Every split bar carries its own direct-labelled key (`quotaKey`); no detached legends. 2px `--surface` gap between segments. Plan badges are neutral.
- No em dashes in visible text; no product names of internal tooling in the UI (metrics view is "metrics", not the vendor name).
- The Admin entry renders only for the Keycloak admin role. People, groups and roles are managed in Keycloak, not rebuilt in the app.
- Groups are isolated tenants. Member-facing screens show only the viewer's group and name it ("Everyone in platform may use", "Other accounts in platform"). The quota segment `public` is labelled "Group". No visibility controls and no group grants anywhere; only the admin console lists groups.
- Grants can never push an owner below the admin's minimum reserve; the grant slider's max enforces it and the hint states it.

## Plain-language sharing copy
- Say "tokens", never quota, ceiling, grant, reserve or pool. Fixed phrases: "Don't let others go over N%", "The other M% are always yours", "Give away what I won't use", "Ask {name}", "{name} asks: can I get N% of your {account} every week?", "Yes, give N%" / "No thanks", "{name} gives you N% every week", "Your queue", "{name} said yes … It's number N in your queue", "New tokens in {time}".
- Every slider has a live sentence under it saying what it means for the user.

## Gateway console links
- One "Gateway console" link in the top bar for admins (new tab, external icon, screen-reader text "(opens in a new tab)"); the only other link is Routing's "Edit in gateway console". Never name the vendor in copy.

## Theme default
- Default preference is `system`: `prefers-color-scheme` picks light or dark, `prefers-contrast: more` picks high contrast, and the page follows live OS changes. Choices: System, Light, Dark, High contrast (web: one cycling button whose label names the current and next theme; desktop: Settings segmented control).
