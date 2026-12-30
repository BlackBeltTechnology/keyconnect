//! L1: `keyconnect://` for the Linux AppImage (desktop-client "Links reach the AppImage", issue #3): when a start
//! registers the handler, and what it keeps in the user's desktop entry.

use keyconnect_desktop::deeplink::{appimage_target, dress_entry, entry_opens};
use std::path::{Path, PathBuf};

const EXE: &str = "/tmp/.mount_KeyCon/usr/bin/keyconnect-desktop";

fn target(appimage: Option<&str>, appdir: Option<&str>, system: &str) -> Option<PathBuf> {
    appimage_target(
        appimage.map(PathBuf::from),
        appdir.map(PathBuf::from),
        Path::new(EXE),
        Path::new(system),
    )
}

#[test]
fn only_a_running_appimage_without_an_installed_package_registers() {
    let app = Some("/home/ana/Apps/KeyConnect.AppImage");
    let dir = Some("/tmp/.mount_KeyCon");
    let absent = "/nonexistent/KeyConnect.desktop";
    assert_eq!(target(app, dir, absent), app.map(PathBuf::from));
    assert_eq!(target(None, dir, absent), None);
    // Inherited from another AppImage (a terminal inside an editor): not this program.
    assert_eq!(target(app, Some("/tmp/.mount_Editor"), absent), None);
    assert_eq!(target(app, None, absent), None);
    // The .deb's own entry handles the scheme.
    assert_eq!(target(app, dir, file!()), None);
}

#[test]
fn an_entry_is_current_only_for_the_same_file_with_the_link_argument() {
    let app = Path::new("/home/ana/KeyConnect@kc.example.com.AppImage");
    let entry = "[Desktop Entry]\nExec=/home/ana/KeyConnect@kc.example.com.AppImage %u\n";
    assert!(entry_opens(entry, app));
    assert!(!entry_opens(
        entry,
        Path::new("/home/ana/KeyConnect.AppImage")
    ));
    assert!(!entry_opens(
        "Exec=/home/ana/KeyConnect@kc.example.com.AppImage\n",
        app
    ));
}

// xdg-open's generic path (no desktop environment) cannot run a quoted command, so quote only when the path needs it.
#[test]
fn the_entry_gets_the_icon_and_quotes_only_where_needed() {
    let icon = Path::new("/home/ana/.local/share/com.keyconnect.desktop/icon.png");
    let written = "[Desktop Entry]\nName=KeyConnect\nExec=\"/home/ana/Apps/K.AppImage\" %u\n";
    let app = Path::new("/home/ana/Apps/K.AppImage");
    let done = dress_entry(written, app, icon).unwrap();
    assert_eq!(
        done,
        "[Desktop Entry]\nName=KeyConnect\nExec=/home/ana/Apps/K.AppImage %u\nIcon=/home/ana/.local/share/com.keyconnect.desktop/icon.png\n"
    );
    assert!(entry_opens(&done, app));
    assert_eq!(dress_entry(&done, app, icon), None);

    let spaced = Path::new("/home/ana/My Apps/K.AppImage");
    let written = "[Desktop Entry]\nExec=\"/home/ana/My Apps/K.AppImage\" %u\n";
    let done = dress_entry(written, spaced, icon).unwrap();
    assert!(done.contains("Exec=\"/home/ana/My Apps/K.AppImage\" %u\n"));
    assert!(entry_opens(&done, spaced));
}
