# KeyConnect UI contract

Single source of truth for cross-screen consistency. Every value references a token in
`openspec/changes/build-keyconnect-gateway/mockups/web/styles/tokens.css` (moves to the live app's
theme layer on promote). No raw colour or size literals outside the token file.

Design Read: `product-ui · developers and team admins · calm, precise, metrics-dense · VARIANCE 2 / MOTION 2 / DENSITY 7`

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
- **Motion**: `--dur-fast`, `--dur-normal`, `--ease`; only `transform`/`opacity` animate; reduced motion honoured.

## Component inventory (one React component each on promote)
Source: `mockups/web/js/components/ui.js`. Props are the function arguments.
`Icon` (Tabler sprite) · `Button` (default, primary, ghost, danger; sm; icon-only needs title) · `Badge` · `Status` (status key → tone + icon + text) ·
`PlanBadge` · `Avatar` · `ProviderLogo` · `Panel` (title, sub, actions, body, foot) · `Stat` / `StatPanel` · `QuotaBar` (segments owner/grant/public/me, reserve marker) ·
`Table` (columns with render + align, empty state, clickable rows) · `Tabs` · `Segmented` · `Field` (label above, hint, error) · `Input` · `Select` (label or aria-label required) ·
`Toggle` · `Alert` · `EmptyState` · `ErrorState` · `SkeletonPanels` · `KV` · `Copyable` · `PageHead` · `Modal` · `Drawer` · `Steps` · `TimeRange` ·
charts: `Chart` (uPlot line/area/stacked/bars), `Gauge`, `Scatter`, `BarList`.

## Invariants
- Label above every field; never placeholder-as-label (NN/g forms).
- One primary action per view or dialog (Von Restorff); destructive actions use `danger` and a confirm dialog that names the outcome.
- Every data view has loading (skeleton), empty (one CTA) and error (retry) states.
- Numbers right-aligned, monospace, `nowrap` in tables (NN/g data tables).
- Quota split: three unrelated hues, colour-blind safe. Owner `--quota-owner` (neutral), named grants `--quota-grant` (blue), public `--quota-public` (magenta). Every split bar carries its own direct-labelled key (`quotaKey`: swatch + name + %, plus Free); no detached legends. Owner is named ("You (owner)" or first name). 2px `--surface` gap between segments. Never amber/green/red (reserved for brand, ok, warn, danger). Plan badges are neutral.
- No em dashes in visible text; no product names of internal tooling in the UI (metrics view is "metrics", not the vendor name).
- Admin pages render only for the Keycloak admin role; members see an "Admins only" state.
