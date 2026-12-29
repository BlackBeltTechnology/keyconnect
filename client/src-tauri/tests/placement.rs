//! L1: own placement logic beside the plugins (task 12.77, test-plan F423; desktop-client "Popover look per
//! platform"). Tray-relative positions come from tauri-plugin-positioner and macOS NSPopover and are not retested.

use keyconnect_desktop::placement::*;

const W: f64 = 420.0;
const H: f64 = 640.0;

fn r(x: f64, y: f64, w: f64, h: f64) -> Rect {
    Rect::new(x, y, w, h)
}

#[test]
fn flyout_above_a_bottom_taskbar() {
    // Positioner's TrayCenter: window bottom at the icon top, inside the 48 px taskbar.
    let work = r(0.0, 0.0, 1920.0, 1032.0);
    let (x, y) = fit_in(work, 1400.0, 1044.0 - H, W, H, WIN_GAP);
    assert_eq!((x, y), (1400.0, 1032.0 - H - WIN_GAP));
}

#[test]
fn flyout_below_a_top_taskbar() {
    // Scenario "Taskbar at the top": positioner puts the window under the icon (y 40), still on the taskbar edge.
    let work = r(0.0, 48.0, 1920.0, 1032.0);
    let (x, y) = fit_in(work, 1700.0, 40.0, W, H, WIN_GAP);
    assert_eq!((x, y), (1920.0 - W - WIN_GAP, 48.0 + WIN_GAP));
}

#[test]
fn flyout_beside_a_left_or_right_taskbar() {
    let left = r(62.0, 0.0, 1858.0, 1080.0);
    assert_eq!(
        fit_in(left, 0.0, 400.0, W, H, WIN_GAP),
        (62.0 + WIN_GAP, 400.0)
    );
    let right = r(0.0, 0.0, 1858.0, 1080.0);
    assert_eq!(
        fit_in(right, 1700.0, 400.0, W, H, WIN_GAP),
        (1858.0 - W - WIN_GAP, 400.0)
    );
}

#[test]
fn gnome_panel_moves_under_the_top_bar() {
    // Positioner's TopRight on a second monitor at x 1920 (2x scale, 64 px top bar).
    let work = r(1920.0, 64.0, 3840.0, 2096.0);
    assert_eq!(
        fit_in(work, 5760.0 - 840.0, 0.0, 840.0, 1280.0, 0.0),
        (5760.0 - 840.0, 64.0)
    );
}

#[test]
fn gnome_on_wayland_uses_xwayland_or_opens_centred() {
    let x11 = linux_look("ubuntu:GNOME", false, true, None);
    assert_eq!(
        x11,
        LinuxLook {
            gnome: true,
            force_x11: false,
            can_position: true
        }
    );
    let xwayland = linux_look("ubuntu:GNOME", true, true, None);
    assert_eq!(
        xwayland,
        LinuxLook {
            gnome: true,
            force_x11: true,
            can_position: true
        }
    );
    // Scenario "Wayland without XWayland": centred.
    let pure = linux_look("ubuntu:GNOME", true, false, None);
    assert_eq!(
        pure,
        LinuxLook {
            gnome: true,
            force_x11: false,
            can_position: false
        }
    );
    // The user's own GDK_BACKEND is kept.
    assert!(!linux_look("GNOME", true, true, Some("wayland")).can_position);
    assert!(linux_look("GNOME", true, true, Some("x11")).can_position);
}

#[test]
fn other_desktops_keep_their_behaviour() {
    let kde = linux_look("KDE", true, true, None);
    assert!(!kde.gnome && !kde.force_x11);
}

// desktop-keep-login: a login start (`--background`) never opens the popover; a start by the user opens it only
// while setup is not finished.
#[test]
fn popover_at_start() {
    for (first_run, needs_setup) in [(true, true), (false, true), (false, false)] {
        assert!(!open_at_start(
            &["KeyConnect", "--background"],
            first_run,
            needs_setup
        ));
    }
    assert!(open_at_start(&["KeyConnect"], true, true));
    assert!(open_at_start(&["KeyConnect"], false, true));
    assert!(!open_at_start(&["KeyConnect"], false, false));
    // Only the exact flag counts.
    assert!(open_at_start(
        &["KeyConnect", "--background-x"],
        false,
        true
    ));
}

// desktop-keep-login: the menu-bar icon counts as placed only with a size and away from the screen origin (the
// NSPopover of an unplaced status item opens at the bottom-left corner).
#[test]
fn tray_icon_placed() {
    assert!(icon_placed(Some(r(1210.0, 0.0, 44.0, 24.0))));
    assert!(icon_placed(Some(r(1800.0, 1040.0, 32.0, 40.0)))); // Windows taskbar at the bottom
    assert!(!icon_placed(None));
    assert!(!icon_placed(Some(r(0.0, 0.0, 0.0, 0.0))));
    assert!(!icon_placed(Some(r(0.0, 0.0, 44.0, 24.0))));
    assert!(!icon_placed(Some(r(1210.0, 0.0, 0.0, 24.0))));
}

// GNOME panel under the tray icon: centred on the pointer, top at the work area of the pointer's monitor.
const PW: f64 = 420.0;
const PH: f64 = 640.0;
fn mon(x: f64, w: f64) -> (Rect, Rect) {
    (r(x, 0.0, w, 1080.0), r(x, 32.0, w, 1048.0))
}

#[test]
fn panel_centres_on_the_pointer_under_the_top_bar() {
    let m = [mon(0.0, 1920.0)];
    assert_eq!(
        gnome_panel_at((1200.0, 10.0), &m, (PW, PH)),
        Some((990.0, 32.0))
    );
}

#[test]
fn panel_at_the_left_of_the_screen_for_a_left_icon() {
    let m = [mon(0.0, 1920.0)];
    assert_eq!(
        gnome_panel_at((60.0, 10.0), &m, (PW, PH)),
        Some((0.0, 32.0))
    );
}

#[test]
fn panel_near_the_right_edge_is_clamped() {
    let m = [mon(0.0, 1920.0)];
    assert_eq!(
        gnome_panel_at((1900.0, 10.0), &m, (PW, PH)),
        Some((1500.0, 32.0))
    );
}

#[test]
fn panel_follows_the_pointer_to_the_second_monitor() {
    let m = [mon(0.0, 1920.0), mon(1920.0, 2560.0)];
    assert_eq!(
        gnome_panel_at((500.0, 10.0), &m, (PW, PH)),
        Some((290.0, 32.0))
    );
    assert_eq!(
        gnome_panel_at((3000.0, 10.0), &m, (PW, PH)),
        Some((2790.0, 32.0))
    );
}

#[test]
fn panel_without_a_pointer_on_any_monitor_is_not_placed() {
    let m = [mon(0.0, 1920.0)];
    assert_eq!(gnome_panel_at((-5.0, 10.0), &m, (PW, PH)), None);
    assert_eq!(gnome_panel_at((100.0, 5000.0), &m, (PW, PH)), None);
}

// fix-linux-desktop-issues 2.2: only a tray-menu open uses the pointer; a link, a second start or the first run, and
// an open without a pointer position go top right of the primary monitor (issue #4).
#[test]
fn only_tray_opens_follow_the_pointer() {
    let top_right = (1500.0, 32.0);
    let m = [mon(0.0, 1920.0), mon(1920.0, 2560.0)];
    // icon in the middle of the right side, at the right edge, on the second monitor
    for (p, want) in [
        ((1500.0, 10.0), (1290.0, 32.0)),
        ((1915.0, 10.0), (1500.0, 32.0)),
        ((3000.0, 10.0), (2790.0, 32.0)),
    ] {
        assert_eq!(gnome_spot(true, Some(p), &m, (PW, PH)), Some(want));
        assert_eq!(gnome_spot(false, Some(p), &m, (PW, PH)), Some(top_right));
    }
    assert_eq!(gnome_spot(true, None, &m, (PW, PH)), Some(top_right));
    // The primary monitor comes first, wherever it is.
    let right_first = [m[1], m[0]];
    assert_eq!(
        gnome_spot(false, None, &right_first, (PW, PH)).unwrap().0,
        m[1].1.x + m[1].1.w - PW
    );
    assert_eq!(gnome_spot(false, None, &[], (PW, PH)), None);
}
