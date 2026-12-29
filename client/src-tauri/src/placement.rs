//! Own popover placement logic left beside the plugins (desktop-client "Popover look per platform"): macOS uses a
//! native NSPopover, Windows and Linux the positioner plugin. Pure, no Tauri types.

/// Rectangle with its top-left corner at (`x`, `y`), physical px.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

impl Rect {
    pub fn new(x: f64, y: f64, w: f64, h: f64) -> Self {
        Rect { x, y, w, h }
    }
}

/// Windows: gap between the flyout, the taskbar and the screen edge (Windows 11 quick settings use 12 px).
pub const WIN_GAP: f64 = 12.0;

/// Moves a window the positioner placed (by monitor, not work area) into the work area, `gap` from its edges:
/// off the taskbar on any edge (Windows) and under the GNOME top bar.
pub fn fit_in(work: Rect, x: f64, y: f64, w: f64, h: f64, gap: f64) -> (f64, f64) {
    let fit = |v: f64, lo: f64, size: f64, len: f64| v.min(lo + len - size - gap).max(lo + gap);
    (fit(x, work.x, w, work.w), fit(y, work.y, h, work.h))
}

/// GNOME panel under the tray icon: centred on the pointer (the Linux tray reports no icon position, the pointer is
/// on the icon's menu), top at the work-area top of the monitor holding the pointer, inside that work area.
/// `monitors` = (full area, work area) pairs. `None` when no monitor holds the pointer (position unknown or stale).
pub fn gnome_panel_at(
    pointer: (f64, f64),
    monitors: &[(Rect, Rect)],
    (w, h): (f64, f64),
) -> Option<(f64, f64)> {
    let (_, work) = monitors.iter().find(|(m, _)| {
        pointer.0 >= m.x && pointer.0 < m.x + m.w && pointer.1 >= m.y && pointer.1 < m.y + m.h
    })?;
    Some(fit_in(*work, pointer.0 - w / 2.0, work.y, w, h, 0.0))
}

/// Where the GNOME panel opens: under the pointer (`gnome_panel_at`) only when opened from the tray menu, whose
/// pointer is on the icon. Any other open (a link, a second start, the first run), or no usable pointer position: top
/// right of the first of `monitors` (the primary one, which has the top bar). Asked of the monitors, not of the
/// window: a window that was never shown has no monitor yet and stayed at the top left (issue #4).
pub fn gnome_spot(
    from_tray: bool,
    pointer: Option<(f64, f64)>,
    monitors: &[(Rect, Rect)],
    size: (f64, f64),
) -> Option<(f64, f64)> {
    pointer
        .filter(|_| from_tray)
        .and_then(|p| gnome_panel_at(p, monitors, size))
        .or_else(|| {
            let (_, work) = monitors.first()?;
            Some(fit_in(*work, work.x + work.w, work.y, size.0, size.1, 0.0))
        })
}

/// Linux start-up decision for the GNOME panel.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LinuxLook {
    /// GNOME session: the popover is the top-right panel.
    pub gnome: bool,
    /// Set `GDK_BACKEND=x11` before GTK starts (Wayland session with XWayland, backend not chosen by the user).
    pub force_x11: bool,
    /// The window can be positioned (X11); otherwise it opens centred.
    pub can_position: bool,
}

/// `desktop` = `XDG_CURRENT_DESKTOP` (e.g. `ubuntu:GNOME`), `wayland` = `WAYLAND_DISPLAY` set, `x11` = `DISPLAY`
/// set (XWayland available under Wayland), `gdk_backend` = `GDK_BACKEND` if set.
pub fn linux_look(desktop: &str, wayland: bool, x11: bool, gdk_backend: Option<&str>) -> LinuxLook {
    let gnome = desktop
        .split(':')
        .any(|d| d.trim().eq_ignore_ascii_case("gnome"));
    let (force_x11, can_position) = match gdk_backend {
        Some(b) => (false, b.split(',').next() == Some("x11") || !wayland),
        None if wayland => (gnome && x11, gnome && x11),
        None => (false, true),
    };
    LinuxLook {
        gnome,
        force_x11,
        can_position,
    }
}

/// Start-up: the login item starts the app with `--background` (autostart plugin args); such a start never opens
/// the popover. A start by the user opens it while setup is not finished (desktop-keep-login).
pub fn open_at_start<S: AsRef<str>>(args: &[S], first_run: bool, needs_setup: bool) -> bool {
    !args.iter().any(|a| a.as_ref() == "--background") && (first_run || needs_setup)
}

/// The tray / menu-bar icon is on screen: it has a size and is away from the origin (an NSPopover shown for an
/// unplaced status item opens at the bottom-left corner of the screen).
pub fn icon_placed(icon: Option<Rect>) -> bool {
    icon.is_some_and(|r| r.w > 0.0 && r.h > 0.0 && (r.x != 0.0 || r.y != 0.0))
}
