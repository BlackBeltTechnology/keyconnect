# Design

## Context

See proposal.md - Why. Today the path is:

```
tray click --> shell on_menu(id) --> show(app, Some(screen)) --emit kc://go--> view actions.go: state.screen = s
```

- The shell already computes the gate: `status.setup = conn.is_none() || !settings.setup_done` (`status_of`).
- `push_status` calls `rebuild_tray` on every status change, so the menu can follow the state without a new
  trigger.
- The first menu is built in `setup` with `build_menu(&handle, "", 0)`, before `resume` loads the state.
- `check_server` stores the server (`settings.remember`) on the wizard's Server step, then pushes status.
- `tray::menu` is a pure model that `tests/rules.rs` covers. `build_menu` hard-codes `enabled = true`.

## Goals / Non-Goals

**Goals:**
- One pure rule in `tray.rs` decides which items are enabled, so L1 can test it.
- The view refuses app screens during setup whatever sends `kc://go`.

**Non-Goals:**
- Hiding items or changing labels. The menu keeps its seven/eight items in the same order.
- Changing what `open_web` does. It already does nothing without a stored server and stays as a fallback.

## Decisions

1. **Disable, don't hide.** `Item` gets `enabled: bool`. `build_menu` passes it to `MenuItem::with_id`. A
   greyed item tells the user the action exists but isn't available yet. Hiding would change the menu's shape
   between states. *Alternative:* hide items. Rejected because the menu would jump around and the order test
   would need a variant per state.

2. **Rule inputs: `ready` and `has_server`.** The signature becomes
   `menu(server: Option<&str>, waiting, linux, ready)`:
   - `asks`, `ask`, `connect`, `settings`: `enabled = ready` (`ready = !status.setup`).
   - `metrics`, `api-access`: `enabled = server.is_some()`; `url` is `None` without a server.
   - `quit`, `open`: always enabled.

   `open_web` calls `tray::menu(...)` to look up URLs and passes `ready = true` there, because only URLs
   matter for that lookup. *Alternative:* a separate `enabled(id, state)` function. Rejected: a second place to
   keep in sync with the item list.

3. **Start-up menu is gated.** `setup` builds the first menu with `server = None, ready = false`. The first
   `push_status` (from `resume`) then enables what the state allows. Before the state is known, an action
   can't leave a wizard that may be needed.

4. **View guard as a second line.** `actions.go(s)`: if `state.status?.setup` and `s` is not `"signin"`,
   return without changing `state.screen` or `state.sheet`. This catches a click from a menu built just
   before a status change (`rebuild_tray` runs after the emit, under the same lock, but the native menu can
   still be open). *Alternative:* guard only in the shell's `on_menu`. Rejected: the view owns screen state,
   and both together cost one line each. The shell also skips `show(...Some(screen))` for gated ids when
   `status.setup` is true, so a stale native menu does nothing visible.

## Risks / Trade-offs

- [A native menu left open across a status change shows stale enabled flags] → the view guard and the
  shell's `on_menu` check keep a stale click harmless.
- [macOS/Windows/Linux menus render disabled items differently] → expected platform behavior. Disabled
  items are still listed, matching the spec's item list.
- [`open_web` passes `ready = true` only to look up URLs] → a comment marks it as a lookup. The enabled flag
  is never read there.
