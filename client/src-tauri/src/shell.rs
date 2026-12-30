//! Tauri shell (desktop-client "Background tray app", "Tray menu", "Setup wizard", "System notifications",
//! "App self-update"; spike 2.15). Thin glue: rules live in the other modules, the view in `ui/`.

use crate::api::{Api, ApiError};
use crate::events::{self, Footer, Out};
use crate::session::{self, ConnectError, SignInError};
use crate::settings::{
    refresh_key, revoke_key, PendingRevoke, Person, Settings, SETTINGS_UNREADABLE,
};
use crate::tokens::{self, Keychain, MemoryStore, SecretStore};
use crate::{
    address, config, deeplink, device, keepalive, login, notify, placement, tray, updates,
};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::{Duration, Instant};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
#[cfg(not(target_os = "macos"))]
use tauri::PhysicalPosition;
use tauri::{AppHandle, Emitter, Manager, State, WebviewWindow};
use tauri_plugin_autostart::ManagerExt as _;
use tauri_plugin_deep_link::DeepLinkExt as _;
use tauri_plugin_notification::NotificationExt as _;
use tauri_plugin_opener::OpenerExt as _;
use tokio::sync::Mutex;
use tokio::task::JoinHandle;

/// "main": the NSPopover plugin looks the tray icon up by this id.
const TRAY_ID: &str = "main";
const LINUX: bool = cfg!(target_os = "linux");

#[derive(Clone)]
struct Conn {
    /// Account id (settings `accounts`).
    account: String,
    /// Set by `attach`: identifies this connection's event stream.
    gen: u64,
    server: String,
    api: Arc<Api>,
    must_update: bool,
    features: Vec<String>,
}

#[derive(Default)]
struct Shared {
    settings: Settings,
    settings_path: PathBuf,
    conn: Option<Conn>,
    footer: Option<Footer>,
    waiting: usize,
    prefs: notify::Prefs,
    events_task: Option<JoinHandle<()>>,
    signin_task: Option<tokio::task::AbortHandle>,
    pending_link: Option<String>,
    /// Server and `who` code of the last "Open in app" link: asked about while somebody else's account is open here.
    link_who: Option<(String, String)>,
    /// A `keyconnect://signin` link waiting for "Continue".
    signin_link: deeplink::Waiting,
    /// The page's sign-in in flight: it holds the provider's port.
    page_login: Option<tokio::task::AbortHandle>,
    notices: Vec<String>,
    /// One connection (and so one `Tokens`) per account resumed or signed in during this run (design.md decision 2):
    /// screens, notification actions and switches all reuse it.
    pool: HashMap<String, Conn>,
    /// Server named by the installer's file (`origin`), offered while the app knows no server; memory only.
    suggested: Option<String>,
    /// Server chosen for the next sign-in (wizard Server step, a link) before any account exists for it; memory only.
    target: Option<String>,
    /// A link's account whose sign-in ended: the next plain sign-in fills that row.
    target_account: Option<String>,
    /// A switch is resuming another account: the current one's events only move its cursor meanwhile.
    switching: bool,
    /// The account row the sign-in in flight was started for.
    signin_row: Option<String>,
    /// Pending revokes of sign-ins in flight (their tokens are not yet accounts): the revoker leaves them alone.
    signin_revokes: std::collections::HashSet<String>,
    /// Revokes that could not be put in the keychain (Linux without a secret service): retried while the app runs.
    mem_revokes: Vec<(PendingRevoke, String)>,
    /// The active account could not resume yet (keychain unreadable, server unreachable without remembered values):
    /// a background retry runs and the footer shows "Reconnecting…" (never-sign-users-out D6).
    retrying: Option<String>,
}

type Shell = Arc<Mutex<Shared>>;

fn store() -> Arc<dyn SecretStore> {
    Arc::new(Keychain)
}

fn save(s: &Shared) {
    let _ = s.settings.save(&s.settings_path);
}

fn now() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

/// Random local id for an account or a pending revoke.
fn new_id() -> String {
    crate::oidc::random_token()[..16].to_string()
}

const MUST_UPDATE_TEXT: &str =
    "KeyConnect must be updated before it can talk to your server. The update installs by itself, or download it from the Desktop app page.";
/// A sign-in that failed inside the app (issue #3: a keychain crash), not at the server.
const SIGN_IN_BROKE: &str = "Sign-in did not finish because of an error in KeyConnect. Try again; if it keeps failing, restart the app.";

/// One account row for the view (desktop-client "Account list in Settings").
#[derive(Serialize)]
struct AccountRow {
    id: String,
    name: Option<String>,
    host: String,
    active: bool,
    ended: bool,
}

fn rows(s: &Shared, server: Option<&str>) -> Vec<AccountRow> {
    s.settings
        .ordered()
        .into_iter()
        .filter(|(_, a)| server.is_none_or(|sv| a.server == sv))
        .map(|(id, a)| AccountRow {
            id: id.clone(),
            name: a.name.clone(),
            host: address::host(&a.server),
            active: s.conn.as_ref().is_some_and(|c| &c.account == id),
            ended: a.ended,
        })
        .collect()
}

#[derive(Serialize)]
struct Status {
    setup: bool,
    /// A session is connected.
    signed_in: bool,
    /// Someone signed in on this computer once: a sign-in needs no setup steps (keep-server-on-sign-in).
    onboarded: bool,
    server: Option<String>,
    /// Address typed before an unfinished first sign-in (`Settings::typed`).
    typed: Option<String>,
    /// Address from the installer's name, only while no server is known (easy-first-sign-in).
    suggested: Option<String>,
    host: String,
    footer: Footer,
    footer_text: String,
    waiting: usize,
    notices: Vec<String>,
    must_update: bool,
    features: Vec<String>,
    theme: String,
    device_label: String,
    os_name: String,
    autostart: bool,
    pending_link: Option<Value>,
    /// Id of the page's sign-in to confirm; only while signed in to the server its link names.
    signin_link: Option<String>,
    placed: Placed,
    accounts: Vec<AccountRow>,
}

/// Server the sign-in screens show: the one chosen for the next sign-in, else the active (else last used) one.
fn shown_server(s: &Shared) -> Option<String> {
    s.target.clone().or_else(|| s.settings.server.clone())
}

/// "You're signed in as Nora here" for an "Open in app" link of another person (easy-first-sign-in D8); `accounts`: theirs
/// here, or none.
fn other_person(s: &Shared) -> Option<Value> {
    let (server, code) = s.link_who.as_ref()?;
    let conn = s.conn.as_ref().filter(|c| &c.server == server)?;
    let theirs = match s.settings.person(server, code) {
        Person::Same => return None,
        Person::Known(id) => Some(id),
        Person::Unknown => None,
    };
    let accounts: Vec<_> = rows(s, Some(server))
        .into_iter()
        .filter(|a| Some(&a.id) == theirs.as_ref())
        .collect();
    let name = s.settings.accounts.get(&conn.account)?.name.clone();
    let text = match &name {
        Some(n) => format!("You're signed in as {n} here"),
        None => "You're signed in to another account here".into(),
    };
    Some(
        json!({"kind": "person", "host": address::host(server), "text": text, "name": name, "accounts": accounts}),
    )
}

fn knows_server(s: &Shared) -> bool {
    shown_server(s).is_some() || !s.settings.accounts.is_empty()
}

fn status_of(app: &AppHandle, s: &Shared) -> Status {
    let host = shown_server(s)
        .as_deref()
        .map(address::host)
        .unwrap_or_default();
    let footer = if s.conn.is_none() && s.retrying.is_some() {
        Footer::Reconnecting
    } else if s.conn.is_none() {
        Footer::SignedOut
    } else {
        s.footer.unwrap_or(Footer::Reconnecting)
    };
    let pending_link = s.pending_link.as_ref().map(|server| {
        let next = deeplink::decide(
            server,
            s.conn.as_ref().map(|c| c.server.as_str()),
            &s.settings.used_servers,
        );
        let accounts = rows(s, Some(server));
        match next {
            deeplink::Next::Switch(h) => {
                json!({"kind": "switch", "host": h, "text": format!("Switch to {h}?"), "accounts": accounts})
            }
            deeplink::Next::Confirm(h) => {
                json!({"kind": "confirm", "host": h, "text": format!("Connect to {h}?"), "accounts": accounts})
            }
            deeplink::Next::Connect if accounts.len() > 1 => {
                json!({"kind": "pick", "host": address::host(server), "text": format!("Switch to {}?", address::host(server)), "accounts": accounts})
            }
            _ => Value::Null,
        }
    });
    let pending_link = pending_link.or_else(|| other_person(s));
    Status {
        setup: needs_setup(s),
        signed_in: s.conn.is_some(),
        onboarded: s.settings.onboarded,
        server: shown_server(s),
        typed: s.settings.typed.clone(),
        suggested: s.suggested.clone().filter(|_| !knows_server(s)),
        footer_text: events::footer_text(footer, &host),
        host,
        footer,
        waiting: s.waiting,
        notices: s.notices.clone(),
        must_update: s.conn.as_ref().is_some_and(|c| c.must_update),
        features: s
            .conn
            .as_ref()
            .map(|c| c.features.clone())
            .unwrap_or_default(),
        theme: s.settings.theme.clone().unwrap_or_else(|| "system".into()),
        device_label: s.settings.device_label.clone().unwrap_or_default(),
        os_name: device::os_name(),
        autostart: app.autolaunch().is_enabled().unwrap_or(false),
        pending_link,
        signin_link: s
            .signin_link
            .here(s.conn.as_ref().map(|c| c.server.as_str()), Instant::now())
            .map(|l| l.login.clone()),
        placed: base_look(),
        accounts: rows(s, None),
    }
}

async fn push_status(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let s = shell.lock().await;
    let st = status_of(app, &s);
    let _ = app.emit("kc://status", &st);
    rebuild_tray(app, &s);
}

fn err_text(e: &ApiError) -> Value {
    match e {
        ApiError::Http { status, detail } => {
            json!({"status": status, "message": detail.as_ref().map(|d| d.message.clone()), "type": detail.as_ref().map(|d| d.type_.clone())})
        }
        ApiError::MustUpdate => json!({"status": 426, "message": session::MUST_UPDATE}),
        ApiError::SignedOut => json!({"status": 401, "message": "Signed out"}),
        ApiError::Network(_) => json!({"status": 0, "message": "The server cannot be reached"}),
        ApiError::Decode(m) => json!({"status": 0, "message": m}),
    }
}

/* ---------- tray and popover ---------- */

fn rebuild_tray(app: &AppHandle, s: &Shared) {
    let Some(tray) = app.tray_by_id(TRAY_ID) else {
        return;
    };
    let server = s.settings.server.as_deref();
    if let Ok(menu) = build_menu(app, server, s.waiting, !needs_setup(s)) {
        let _ = tray.set_menu(Some(menu));
    }
    // Indicator for waiting asks (title next to the icon where the platform shows one).
    let _ = tray.set_title(if s.waiting > 0 {
        Some(s.waiting.to_string())
    } else {
        None::<String>
    });
    let signed_out = s.conn.is_none() && s.settings.server.is_some();
    let _ = tray.set_tooltip(Some(tray::tooltip(s.waiting, signed_out)));
}

/// The tray icon's screen rectangle, if the platform reports one.
fn tray_rect(app: &AppHandle) -> Option<placement::Rect> {
    let r = app.tray_by_id(TRAY_ID)?.rect().ok()??;
    let (p, s) = (
        r.position.to_physical::<f64>(1.0),
        r.size.to_physical::<f64>(1.0),
    );
    Some(placement::Rect::new(p.x, p.y, s.width, s.height))
}

/// Popover opened by the app itself (start, link, session ended): wait up to 5 s for the tray icon to be placed so
/// it opens at the icon. macOS: an NSPopover of an unplaced status item opens at the bottom-left of the screen, so
/// it is not opened at all then (desktop-keep-login).
async fn show_placed(app: &AppHandle) {
    for _ in 0..50 {
        if placement::icon_placed(tray_rect(app)) {
            return show(app, None);
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        return;
    }
    show(app, None);
}

/// The app shows the setup wizard or the sign-in screen (`status.setup`); the tray's app items are off then.
fn needs_setup(s: &Shared) -> bool {
    s.conn.is_none() || !s.settings.setup_done
}

fn build_menu(
    app: &AppHandle,
    server: Option<&str>,
    waiting: usize,
    ready: bool,
) -> tauri::Result<Menu<tauri::Wry>> {
    let menu = Menu::new(app)?;
    for item in tray::menu(server, waiting, LINUX, ready) {
        if item.separator_before {
            menu.append(&PredefinedMenuItem::separator(app)?)?;
        }
        menu.append(&MenuItem::with_id(
            app,
            item.id,
            &item.label,
            item.enabled,
            None::<&str>,
        )?)?;
    }
    Ok(menu)
}

fn popover(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

/// True while a sign-in or account connection waits for the browser: the popover then stays open when the
/// browser takes focus (it normally hides on blur; macOS: the NSPopover stops being transient).
static BROWSER_FLOW: AtomicBool = AtomicBool::new(false);

/// Marks a browser flow for its lifetime; on drop (done, failed or cancelled) the popover comes back to the front.
struct BrowserFlow(AppHandle);

impl BrowserFlow {
    fn start(app: &AppHandle) -> Self {
        BROWSER_FLOW.store(true, Ordering::SeqCst);
        keep_open(app, true);
        BrowserFlow(app.clone())
    }
}

impl Drop for BrowserFlow {
    fn drop(&mut self) {
        BROWSER_FLOW.store(false, Ordering::SeqCst);
        keep_open(&self.0, false);
        front(&self.0);
    }
}

/// Popover look the view draws (desktop-client "Popover look per platform"), sent as `kc://placed` before every
/// show and in the status: `mac` (inside a native NSPopover), `win` (flyout), `gnome` (top-right panel) or `plain`
/// (other Linux desktops: a normal window). `translucent`: the NSPopover material or Mica / Acrylic is behind.
#[derive(Clone, Serialize)]
struct Placed {
    look: &'static str,
    translucent: bool,
}

static TRANSLUCENT: AtomicBool = AtomicBool::new(false);
/// macOS: the window content moved into the NSPopover (needs the tray icon).
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
static NSPOPOVER: AtomicBool = AtomicBool::new(false);
/// Linux start-up decision (GNOME panel, X11 backend), made before GTK starts.
static LINUX_LOOK: OnceLock<placement::LinuxLook> = OnceLock::new();

/// Where the GNOME panel was placed last: the window manager places a window anew each time it is shown (issue #4), so
/// `front` moves it back there.
#[cfg(not(target_os = "macos"))]
static GNOME_SPOT: std::sync::Mutex<Option<(f64, f64)>> = std::sync::Mutex::new(None);

fn gnome() -> bool {
    LINUX_LOOK.get().is_some_and(|l| l.gnome)
}

fn base_look() -> Placed {
    let look = if cfg!(target_os = "macos") {
        "mac"
    } else if cfg!(target_os = "windows") {
        "win"
    } else if gnome() {
        "gnome"
    } else {
        "plain"
    };
    Placed {
        look,
        translucent: TRANSLUCENT.load(Ordering::SeqCst),
    }
}

/// Windows: flyout at the tray icon (positioner `TrayCenter`; bottom right before the first tray click), kept off
/// the taskbar. GNOME: `placement::gnome_spot`, under the top bar. Other Linux desktops, or GNOME on Wayland without
/// XWayland: centred.
#[cfg(not(target_os = "macos"))]
fn place(w: &WebviewWindow, from_tray: bool) {
    use tauri_plugin_positioner::{Position, WindowExt as _};
    let gap = if cfg!(target_os = "windows") {
        if w.move_window_constrained(Position::TrayCenter).is_err() {
            let _ = w.move_window(Position::BottomRight);
        }
        placement::WIN_GAP
    } else if gnome() && LINUX_LOOK.get().is_some_and(|l| l.can_position) {
        // Opened from the tray menu: under the tray icon (the pointer is on its menu). Any other open (a link, a
        // second start, the first run) or no usable pointer: top right of the primary monitor.
        // The size comes from the window's config: GTK reports a wrong one until the window was shown once (issue #4).
        let config = w.app_handle().config().app.windows.first();
        if let (Some(c), Ok(scale), Ok(mut ms)) = (config, w.scale_factor(), w.available_monitors())
        {
            let size = (c.width * scale, c.height * scale);
            if let Ok(Some(p)) = w.primary_monitor() {
                ms.sort_by_key(|m| m.position() != p.position());
            }
            let area = |a: &tauri::PhysicalRect<i32, u32>| {
                placement::Rect::new(
                    a.position.x as f64,
                    a.position.y as f64,
                    a.size.width as f64,
                    a.size.height as f64,
                )
            };
            let mons: Vec<_> = ms
                .iter()
                .map(|m| {
                    let f = placement::Rect::new(
                        m.position().x as f64,
                        m.position().y as f64,
                        m.size().width as f64,
                        m.size().height as f64,
                    );
                    (f, area(m.work_area()))
                })
                .collect();
            let pointer = w.cursor_position().ok().map(|c| (c.x, c.y));
            if let Some((x, y)) = placement::gnome_spot(from_tray, pointer, &mons, size) {
                let _ = w.set_position(PhysicalPosition::new(x, y)); // the view's transparent padding is the margin
                *GNOME_SPOT.lock().unwrap_or_else(|e| e.into_inner()) = Some((x, y));
            }
        }
        return;
    } else {
        let _ = w.center();
        return;
    };
    if let (Ok(p), Ok(s), Ok(Some(m))) = (w.outer_position(), w.outer_size(), w.current_monitor()) {
        let a = m.work_area();
        let work = placement::Rect::new(
            a.position.x as f64,
            a.position.y as f64,
            a.size.width as f64,
            a.size.height as f64,
        );
        let (x, y) = placement::fit_in(
            work,
            p.x as f64,
            p.y as f64,
            s.width as f64,
            s.height as f64,
            gap * m.scale_factor(),
        );
        let _ = w.set_position(PhysicalPosition::new(x, y));
    }
}

/// macOS: the native NSPopover runs on the main thread; activating the app gives the view the keyboard.
#[cfg(target_os = "macos")]
fn on_main(app: &AppHandle, f: impl FnOnce(&AppHandle) + Send + 'static) {
    let a = app.clone();
    let _ = app.run_on_main_thread(move || f(&a));
}

#[cfg(target_os = "macos")]
fn activate() {
    if let Some(mtm) = objc2_foundation::MainThreadMarker::new() {
        #[allow(deprecated)] // `activate` needs macOS 14
        objc2_app_kit::NSApplication::sharedApplication(mtm).activateIgnoringOtherApps(true);
    }
}

/// Brings the popover back to the front without moving it.
fn front(app: &AppHandle) {
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        use tauri_plugin_nspopover::AppExt as _;
        return on_main(app, |a| {
            activate();
            a.show_popover();
        });
    }
    if let Some(w) = popover(app) {
        let _ = w.show();
        #[cfg(not(target_os = "macos"))]
        if let Some((x, y)) = *GNOME_SPOT.lock().unwrap_or_else(|e| e.into_inner()) {
            let _ = w.set_position(PhysicalPosition::new(x, y));
        }
        let _ = w.set_focus();
    }
}

fn is_shown(app: &AppHandle) -> bool {
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        use tauri_plugin_nspopover::AppExt as _;
        return app.is_popover_shown();
    }
    popover(app).is_some_and(|w| w.is_visible().unwrap_or(false))
}

fn dismiss(app: &AppHandle) {
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        use tauri_plugin_nspopover::AppExt as _;
        return on_main(app, |a| a.hide_popover());
    }
    if let Some(w) = popover(app) {
        let _ = w.hide();
    }
}

/// macOS: a transient NSPopover closes when another app takes focus; during a browser flow it must stay.
fn keep_open(app: &AppHandle, on: bool) {
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        use objc2_app_kit::NSPopoverBehavior;
        use tauri_plugin_nspopover::AppExt as _;
        on_main(app, move |a| {
            let behavior = if on {
                NSPopoverBehavior::ApplicationDefined
            } else {
                NSPopoverBehavior::Transient
            };
            a.ns_popover().setBehavior(behavior);
        });
    }
    let _ = (app, on);
}

/// Windows: rounded corners, Mica on Windows 11 (Acrylic if Mica fails), opaque on Windows 10. Returns whether a
/// translucent backdrop is on.
#[cfg(target_os = "windows")]
fn apply_backdrop(w: &WebviewWindow) -> bool {
    use windows_sys::Win32::Graphics::Dwm::{
        DwmSetWindowAttribute, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND,
    };
    if let Ok(hwnd) = w.hwnd() {
        let pref = DWMWCP_ROUND;
        // SAFETY: valid window handle; the attribute value is a 4-byte DWM_WINDOW_CORNER_PREFERENCE.
        unsafe {
            DwmSetWindowAttribute(
                hwnd.0 as _,
                DWMWA_WINDOW_CORNER_PREFERENCE as _,
                &pref as *const _ as *const std::ffi::c_void,
                std::mem::size_of_val(&pref) as u32,
            );
        }
    }
    windows_version::OsVersion::current().build >= 22000
        && (window_vibrancy::apply_mica(w, None).is_ok()
            || window_vibrancy::apply_acrylic(w, None).is_ok())
}

/// The NSPopover material or the Mica backdrop follows a forced app theme, so it matches the view.
fn apply_theme(app: &AppHandle, theme: Option<&str>) {
    let dark = match theme {
        Some("light") => Some(false),
        Some("dark" | "contrast") => Some(true),
        _ => None,
    };
    #[cfg(target_os = "macos")]
    if NSPOPOVER.load(Ordering::SeqCst) {
        use objc2_app_kit::{NSAppearance, NSAppearanceNameAqua, NSAppearanceNameDarkAqua};
        use tauri_plugin_nspopover::AppExt as _;
        on_main(app, move |a| {
            // SAFETY: main thread; AppKit's named appearances are static.
            unsafe {
                let look = dark.and_then(|d| {
                    NSAppearance::appearanceNamed(if d {
                        NSAppearanceNameDarkAqua
                    } else {
                        NSAppearanceNameAqua
                    })
                });
                a.ns_popover().setAppearance(look.as_deref());
            }
        });
    }
    if cfg!(target_os = "windows") {
        if let Some(w) = popover(app) {
            let _ = w.set_theme(dark.map(|d| {
                if d {
                    tauri::Theme::Dark
                } else {
                    tauri::Theme::Light
                }
            }));
        }
    }
}

/// The panel's web process ended (crash, out of memory, killed): the page is gone and the window shows its last picture.
/// Load it again, a few times in a row at most; after that the next opening does (`check_panel`).
fn web_process_ended(app: &AppHandle, why: &str) {
    static PAST: std::sync::Mutex<Vec<Instant>> = std::sync::Mutex::new(Vec::new());
    let again = keepalive::may_reload(
        &mut PAST.lock().unwrap_or_else(|e| e.into_inner()),
        Instant::now(),
    );
    eprintln!(
        "panel: its web process ended ({why}), {}",
        if again {
            "loading it again"
        } else {
            "too often: loading it again when it is opened"
        }
    );
    if again {
        reload_panel(app);
    }
}

fn reload_panel(app: &AppHandle) {
    if let Some(Err(e)) = popover(app).map(|w| w.reload()) {
        eprintln!("panel: could not load again: {e}");
    }
}

/// Linux and Windows: tells `web_process_ended` (macOS: `on_web_content_process_terminate` in `run`).
#[cfg(target_os = "linux")]
fn watch_web_process(app: &AppHandle, w: &WebviewWindow) {
    use webkit2gtk::{WebProcessTerminationReason, WebViewExt as _};
    let app = app.clone();
    let _ = w.with_webview(move |v| {
        v.inner().connect_web_process_terminated(move |_, why| {
            // `check_panel` ended it and loads the panel itself
            if why != WebProcessTerminationReason::TerminatedByApi {
                web_process_ended(&app, &format!("{why:?}"));
            }
        });
    });
}

#[cfg(target_os = "windows")]
fn watch_web_process(app: &AppHandle, w: &WebviewWindow) {
    use webview2_com::{Microsoft::Web::WebView2::Win32::*, ProcessFailedEventHandler};
    let app = app.clone();
    let _ = w.with_webview(move |v| {
        let ended = ProcessFailedEventHandler::create(Box::new(move |_, args| {
            let mut kind = COREWEBVIEW2_PROCESS_FAILED_KIND::default();
            if let Some(a) = args {
                // SAFETY: WebView2 calls this on the main thread with valid arguments; `kind` outlives the call.
                unsafe { a.ProcessFailedKind(&mut kind)? };
            }
            // The other kinds (GPU, utility, a frame) come back by themselves.
            if kind == COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED {
                web_process_ended(&app, "render process exited");
            }
            Ok(())
        }));
        // SAFETY: main thread, a live controller; WebView2 keeps its own reference to the handler.
        let added = unsafe {
            v.controller()
                .CoreWebView2()
                .and_then(|c| c.add_ProcessFailed(&ended, &mut 0))
        };
        if let Err(e) = added {
            eprintln!("panel: its web process is not watched: {e}");
        }
    });
}

/// The panel was opened: its page must answer within 5 s, else its web process is gone or stuck and it loads again.
fn check_panel(app: &AppHandle) {
    static CHECKING: AtomicBool = AtomicBool::new(false);
    if CHECKING.swap(true, Ordering::SeqCst) {
        return;
    }
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let alive = Arc::new(AtomicBool::new(false));
        for _ in 0..5 {
            let (Some(w), a) = (popover(&app), alive.clone()) else {
                break;
            };
            let _ = w.eval_with_callback("1", move |r| {
                a.fetch_or(r == "1", Ordering::SeqCst);
            });
            tokio::time::sleep(Duration::from_secs(1)).await;
            if alive.load(Ordering::SeqCst) {
                break;
            }
        }
        if !alive.load(Ordering::SeqCst) {
            eprintln!("panel: it does not answer, loading it again");
            #[cfg(target_os = "linux")]
            if let Some(w) = popover(&app) {
                // A stuck process would not load anything.
                use webkit2gtk::WebViewExt as _;
                let _ = w.with_webview(|v| v.inner().terminate_web_process());
            }
            reload_panel(&app);
        }
        CHECKING.store(false, Ordering::SeqCst);
    });
}

/// Show the popover in its platform place (macOS: NSPopover under the menu-bar icon; Windows: at the tray icon;
/// GNOME: top right; other Linux desktops: centred).
fn show(app: &AppHandle, screen: Option<&str>) {
    show_at(app, screen, false)
}

/// `from_tray`: opened from the tray menu (GNOME places the panel under the pointer, which is on that menu).
fn show_at(app: &AppHandle, screen: Option<&str>, from_tray: bool) {
    let Some(w) = popover(app) else { return };
    let _ = app.emit("kc://placed", base_look());
    #[cfg(not(target_os = "macos"))]
    place(&w, from_tray);
    #[cfg(target_os = "macos")]
    let _ = from_tray;
    #[cfg(target_os = "macos")]
    if !NSPOPOVER.load(Ordering::SeqCst) {
        let _ = w.center(); // no tray icon: a plain window
    }
    front(app);
    check_panel(app);
    if let Some(s) = screen {
        let _ = app.emit("kc://go", s);
    }
}

fn open_web(app: &AppHandle, page: &str) {
    let shell = app.state::<Shell>().inner().clone();
    let app = app.clone();
    let page = page.to_string();
    tauri::async_runtime::spawn(async move {
        let server = shell.lock().await.settings.server.clone();
        if let Some(server) = server {
            // URL lookup only; the enabled flags are not read here.
            let url = tray::menu(Some(&server), 0, false, true)
                .into_iter()
                .find(|i| i.id == page)
                .and_then(|i| i.url);
            if let Some(url) = url {
                let _ = app.opener().open_url(url, None::<&str>);
            }
        }
    });
}

/// App screens from the tray; nothing while setup or a sign-in is needed (a menu built before the state changed).
fn show_gated(app: &AppHandle, screen: &'static str) {
    let shell = app.state::<Shell>().inner().clone();
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if !needs_setup(&*shell.lock().await) {
            show_at(&app, Some(screen), true);
        }
    });
}

fn on_menu(app: &AppHandle, id: &str) {
    match id {
        "open" => show_at(app, None, true),
        "asks" => show_gated(app, "requests"),
        "ask" => show_gated(app, "ask"),
        "connect" => show_gated(app, "connect"),
        "settings" => show_gated(app, "settings"),
        "metrics" | "api-access" => open_web(app, id),
        "quit" => app.exit(0),
        _ => {}
    }
}

/* ---------- connection lifecycle ---------- */

/// Serialises everything that creates, replaces or removes an account's connection (switch, sign-in result,
/// sign out, remove, a notification action building one), so one account never gets two `Tokens` on its keychain
/// entry and `active` always matches the live connection (desktop-remember-servers design 2).
static ACCOUNTS: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
/// Connection generation: events of a replaced connection (even of the same account) are recognised and dropped.
static GENERATION: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);

/// App start: convert an older version's sign-in, drop orphaned pending revokes, start the revoker, resume the
/// active account.
async fn resume(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    {
        let mut s = shell.lock().await;
        let path = s.settings_path.clone();
        let store = store();
        s.settings
            .migrate(&*store, &mut new_id, &mut |st: &Settings| {
                st.save(&path).is_ok()
            });
        s.settings.drop_orphan_revokes(&*store);
        s.settings.mark_missing_ended(&*store);
        if s.settings.unreadable {
            notify::add_notice(&mut s.notices, SETTINGS_UNREADABLE);
            s.settings.unreadable = false;
        }
        if s.settings.accounts_v == 0 && s.settings.server.is_some() {
            // The conversion waits for a readable keychain (Migration Plan step 5).
            notify::add_notice(&mut s.notices, tokens::KEYCHAIN_UNREADABLE);
        }
        save(&s);
    }
    start_revoker(app);
    let active = shell.lock().await.settings.active.clone();
    if let Some(id) = active {
        if let Err(e) = connect_account(app, &id).await {
            let retry = e == "signin";
            if !retry {
                notify::add_notice(&mut shell.lock().await.notices, &e);
            }
            push_status(app).await;
            if retry {
                start_retry(app, id);
            }
        }
    }
    start_keepalive(app);
}

/// The active account did not resume at start although its row does not show "Sign in" (its token is kept: the
/// keychain was unreadable or the server unreachable without remembered values). Retry 5 s doubling to 5 min until it
/// resumes, the row shows "Sign in" (definitive), or someone signs in or switches meanwhile (never-sign-users-out D6).
fn start_retry(app: &AppHandle, id: String) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let shell = app.state::<Shell>().inner().clone();
        let mut n = 0;
        loop {
            {
                let mut s = shell.lock().await;
                let ended = s.settings.accounts.get(&id).is_none_or(|a| a.ended);
                if ended || s.conn.is_some() || s.settings.active.as_deref() != Some(&id) {
                    s.retrying = None;
                    break;
                }
                s.retrying = Some(id.clone());
            }
            push_status(&app).await;
            tokio::time::sleep(keepalive::retry_delay(n)).await;
            n += 1;
            if connect_account(&app, &id).await.is_ok() {
                let mut s = shell.lock().await;
                s.retrying = None;
                s.notices.retain(|m| m != tokens::KEYCHAIN_UNREADABLE);
                drop(s);
                push_status(&app).await;
                break;
            }
        }
    });
}

/// Refresh every remembered account's session at start and whenever `keepalive::EVERY` has passed, so a running app
/// never reaches Keycloak's offline idle timeout (never-sign-users-out D4). `invalid_grant` marks the row "Sign in";
/// other failures wait for the next check.
fn start_keepalive(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let mut last: HashMap<String, std::time::SystemTime> = HashMap::new();
        loop {
            keepalive_pass(&app, &mut last).await;
            tokio::time::sleep(keepalive::CHECK).await;
        }
    });
}

async fn keepalive_pass(app: &AppHandle, last: &mut HashMap<String, std::time::SystemTime>) {
    let shell = app.state::<Shell>().inner().clone();
    let ids: Vec<String> = {
        let s = shell.lock().await;
        s.settings
            .accounts
            .iter()
            .filter(|(_, a)| !a.ended)
            .map(|(id, _)| id.clone())
            .collect()
    };
    for id in ids {
        if !keepalive::due(last.get(&id).copied(), std::time::SystemTime::now()) {
            continue;
        }
        let conn = {
            let _one = ACCOUNTS.lock().await;
            account_conn(app, &id).await
        };
        let Some(tokens) = conn.ok().and_then(|c| c.api.tokens().cloned()) else {
            continue;
        };
        match tokens.refresh_now().await {
            Ok(()) => {
                last.insert(id, std::time::SystemTime::now());
            }
            Err(ApiError::SignedOut) => session_gone(app, &id).await,
            Err(_) => {}
        }
    }
}

/// Keycloak refused account `id`'s refresh (`invalid_grant`): the active one goes to the signed-out screen, another
/// one only shows "Sign in".
async fn session_gone(app: &AppHandle, id: &str) {
    let shell = app.state::<Shell>().inner().clone();
    let gen = {
        let mut s = shell.lock().await;
        match s.conn.as_ref().filter(|c| c.account == id).map(|c| c.gen) {
            Some(gen) => Some(gen),
            None => {
                s.pool.remove(id);
                s.settings.mark_ended(id);
                save(&s);
                None
            }
        }
    };
    match gen {
        Some(gen) => forget_session(app, gen).await,
        None => push_status(app).await,
    }
}

/// The connection of account `id`: this run's (pool), else its stored session resumed and pooled. Callers hold
/// `ACCOUNTS`. `Err("signin")`: no usable stored session (the row shows "Sign in"); other errors are texts.
async fn account_conn(app: &AppHandle, id: &str) -> Result<Conn, String> {
    let shell = app.state::<Shell>().inner().clone();
    let (acc, pooled) = {
        let s = shell.lock().await;
        let acc = s.settings.accounts.get(id).cloned().ok_or("signin")?;
        (acc, s.pool.get(id).cloned())
    };
    if let Some(c) = pooled {
        return Ok(c);
    }
    let remembered = acc.issuer.clone().zip(acc.client_id.clone());
    match session::resume(&acc.server, &refresh_key(id), remembered, store()).await {
        session::ResumeOutcome::Resumed(r) => {
            let conn = Conn {
                account: id.into(),
                gen: 0,
                server: acc.server.clone(),
                api: r.conn.api,
                must_update: r.must_update,
                features: r.features,
            };
            let mut s = shell.lock().await;
            if let Some(cfg) = &r.remember {
                s.settings
                    .remember_config(id, &cfg.issuer, &cfg.desktop_client_id);
                save(&s);
            }
            s.pool.insert(id.into(), conn.clone());
            Ok(conn)
        }
        session::ResumeOutcome::NeedsSignIn {
            keychain_unreadable,
        } => {
            let mut s = shell.lock().await;
            // "Sign in" only when no token is stored (not for a locked keychain or an unreachable server).
            if matches!(store().get(&refresh_key(id)), Ok(None)) {
                s.settings.mark_ended(id);
                save(&s);
            }
            if keychain_unreadable {
                notify::add_notice(&mut s.notices, tokens::KEYCHAIN_UNREADABLE);
            }
            Err("signin".into())
        }
        session::ResumeOutcome::Mismatch => Err(config::VERSION_MISMATCH.into()),
    }
}

/// Switch to (or start on) account `id` (desktop-client "Switch between accounts", "A failed switch keeps the
/// current account"): its session must refresh before it becomes active; a refused session marks the row "Sign
/// in" and keeps the current account; an unreachable server with valid remembered values still switches.
async fn connect_account(app: &AppHandle, id: &str) -> Result<(), String> {
    let _one = ACCOUNTS.lock().await;
    connect_locked(app, id).await
}

async fn connect_locked(app: &AppHandle, id: &str) -> Result<(), String> {
    let shell = app.state::<Shell>().inner().clone();
    // While the chosen account resumes, the current one's events only move its cursor (no notification for an
    // account being left); its end-of-session events still count.
    shell.lock().await.switching = true;
    let checked = check_account(app, id).await;
    shell.lock().await.switching = false;
    let conn = checked?;
    {
        let mut s = shell.lock().await;
        if !s.settings.accounts.contains_key(id) {
            return Err("signin".into());
        }
        s.settings.activate(id, now());
        s.target = None;
        save(&s);
    }
    attach(app, conn).await;
    Ok(())
}

/// The chosen account's connection, its session refreshed (a switch costs one refresh, design 3).
async fn check_account(app: &AppHandle, id: &str) -> Result<Conn, String> {
    let shell = app.state::<Shell>().inner().clone();
    let conn = account_conn(app, id).await?;
    if conn.must_update {
        return Err(MUST_UPDATE_TEXT.into());
    }
    if let Err(ApiError::SignedOut) = conn.api.bearer().await {
        let mut s = shell.lock().await;
        s.pool.remove(id);
        s.settings.mark_ended(id);
        save(&s);
        return Err("signin".into());
    }
    Ok(conn)
}

/// Make `conn` current: start the event stream (tagged with its account and a new generation), load asks and
/// notification switches, check for updates.
async fn attach(app: &AppHandle, mut conn: Conn) {
    let shell = app.state::<Shell>().inner().clone();
    conn.gen = GENERATION.fetch_add(1, Ordering::SeqCst);
    let api = conn.api.clone();
    let (account, gen) = (conn.account.clone(), conn.gen);
    let last_id = {
        let mut s = shell.lock().await;
        if let Some(t) = s.events_task.take() {
            t.abort();
        }
        s.pool.insert(account.clone(), conn.clone());
        s.conn = Some(conn);
        s.settings.signed_in();
        save(&s);
        s.footer = Some(Footer::Reconnecting);
        s.waiting = 0;
        s.settings
            .accounts
            .get(&account)
            .map(|a| a.last_event_id)
            .unwrap_or_default()
    };
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tauri::async_runtime::spawn(events::run(
        api.clone(),
        last_id,
        events::Timing::default(),
        tx,
    ));
    let tauri::async_runtime::JoinHandle::Tokio(task) = task;
    shell.lock().await.events_task = Some(task);
    let app2 = app.clone();
    tauri::async_runtime::spawn(async move {
        while let Some(out) = rx.recv().await {
            on_event(&app2, &account, gen, out).await;
        }
    });
    reload(app).await;
    // Off the caller's path: an update download must not hold `ACCOUNTS` (sign out, switches wait on it).
    let app = app.clone();
    tauri::async_runtime::spawn(async move { check_updates(&app).await });
}

/// Asks count (tray) and notification switches; the view reloads its own data on `kc://refresh`.
async fn reload(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let Some((api, account, gen)) = shell
        .lock()
        .await
        .conn
        .as_ref()
        .map(|c| (c.api.clone(), c.account.clone(), c.gen))
    else {
        return;
    };
    if let Ok(asks) = api.asks().await {
        shell.lock().await.waiting = asks.incoming.iter().filter(|a| a.status == "open").count();
    }
    if let Ok(me) = api.me().await {
        let learn = {
            let mut s = shell.lock().await;
            s.prefs = notify::Prefs::from(&me.notifications);
            // An account converted from an older version learns who it is here (only for the connection the answer
            // came from: a switch may have happened meanwhile).
            is_current(&s, gen)
                && s.settings.accounts.get(&account).is_some_and(|a| {
                    a.user_id.as_deref() != Some(me.user_id.as_str())
                        || a.name.as_deref() != Some(me.name.as_str())
                })
        };
        if learn {
            // Off this path (`reload` runs inside `attach`, which may hold `ACCOUNTS`). A second row of the same
            // person merges into this one: its revoke is queued before the settings without it are saved.
            let app = app.clone();
            tauri::async_runtime::spawn(async move {
                let _one = ACCOUNTS.lock().await;
                let shell = app.state::<Shell>().inner().clone();
                let dup = {
                    let s = shell.lock().await;
                    let server = s.settings.accounts.get(&account).map(|a| a.server.clone());
                    s.settings
                        .accounts
                        .iter()
                        .find(|(k, a)| {
                            **k != account
                                && Some(&a.server) == server.as_ref()
                                && a.user_id.as_deref() == Some(me.user_id.as_str())
                        })
                        .map(|(k, a)| (k.clone(), a.clone()))
                };
                let queued = match &dup {
                    Some((m, acc)) => retire(&app, m, acc).await,
                    None => true,
                };
                {
                    let mut s = shell.lock().await;
                    s.settings.learn_identity(&account, &me.user_id, &me.name);
                    save(&s);
                }
                if let Some((m, _)) = dup {
                    drop_entry(&m, queued);
                }
                push_status(&app).await;
            });
        }
    }
    let _ = app.emit("kc://refresh", ());
    push_status(app).await;
}

fn is_current(s: &Shared, gen: u64) -> bool {
    s.conn.as_ref().is_some_and(|c| c.gen == gen)
}

/// An event of a connection's stream: its account's cursor always moves; everything else only while that very
/// connection is the active one (desktop-client "Only the active account is live").
async fn on_event(app: &AppHandle, account: &str, gen: u64, out: Out) {
    let shell = app.state::<Shell>().inner().clone();
    if let Out::Event(ev) = &out {
        let mut s = shell.lock().await;
        s.settings.on_event(account, ev.id);
        save(&s);
    }
    {
        let s = shell.lock().await;
        let quiet = s.switching && matches!(out, Out::Event(_) | Out::Footer(_) | Out::Resync);
        if !is_current(&s, gen) || quiet {
            return;
        }
    }
    match out {
        Out::Footer(f) => {
            shell.lock().await.footer = Some(f);
            push_status(app).await;
        }
        Out::Resync => reload(app).await,
        Out::SignedOut => {
            forget_session(app, gen).await;
        }
        Out::MustUpdate => {
            if let Some(c) = shell.lock().await.conn.as_mut() {
                c.must_update = true;
            }
            push_status(app).await;
        }
        Out::Event(ev) => {
            let prefs = shell.lock().await.prefs.clone();
            if notify::should_notify(&prefs, &ev.type_) {
                raise_notification(app, account, &ev);
            }
            let _ = app.emit(
                "kc://event",
                &json!({"id": ev.id, "type": ev.type_, "data": ev.data}),
            );
            if ev.type_.starts_with("ask.")
                || ev.type_.starts_with("gift.")
                || ev.type_ == "membership.changed"
            {
                reload(app).await;
            }
        }
    }
}

/// The active connection's session is gone (revoked, refresh refused): forget its token, keep the account showing
/// "Sign in", show the signed-out screen. A replaced connection (other generation) changes nothing.
async fn forget_session(app: &AppHandle, gen: u64) {
    let _one = ACCOUNTS.lock().await;
    let shell = app.state::<Shell>().inner().clone();
    let tokens = {
        let mut s = shell.lock().await;
        if !is_current(&s, gen) {
            return;
        }
        if let Some(t) = s.events_task.take() {
            t.abort();
        }
        let c = s.conn.take().expect("current");
        s.footer = None;
        s.waiting = 0;
        s.settings
            .accounts
            .get(&c.account)
            .cloned()
            .map(|a| (c.account, a))
    };
    // `SignedOut` only follows Keycloak's `invalid_grant` (never-sign-users-out D2), so the session is already gone;
    // the queued revoke is cleanup and never ends a live session.
    if let Some((id, acc)) = tokens {
        let queued = retire(app, &id, &acc).await;
        {
            let mut s = shell.lock().await;
            s.settings.mark_ended(&id);
            save(&s);
        }
        drop_entry(&id, queued);
    }
    push_status(app).await;
    let _ = app.emit("kc://go", "signin");
    show_placed(app).await;
}

/// Revoke account `id`'s session (it was replaced, merged or signed out): its `Tokens` stops and its token goes to
/// a pending revoke with its own issuer (design 5 order); the caller saves the settings without the account, then
/// calls `drop_entry`. True when the revoke is stored (or there was nothing to revoke). Callers hold `ACCOUNTS`.
async fn retire(app: &AppHandle, id: &str, acc: &crate::settings::Account) -> bool {
    let pooled = {
        let shell = app.state::<Shell>().inner().clone();
        let mut s = shell.lock().await;
        s.pool.remove(id).and_then(|c| c.api.tokens().cloned())
    };
    let token = match &pooled {
        Some(t) => t.detach().await,
        None => None,
    }
    .map(|t| Ok(Some(t)))
    .unwrap_or_else(|| store().get(&refresh_key(id)));
    let token = match token {
        Ok(t) => t,
        Err(_) => return false, // keychain unreadable: keep the entry, a later start can still revoke it
    };
    match token {
        Some(t) => {
            revoke_later_quiet(
                app,
                &acc.server,
                acc.issuer.as_deref().unwrap_or_default(),
                acc.client_id.as_deref().unwrap_or_default(),
                t,
            )
            .await
        }
        None => true,
    }
}

/// Last step of retiring account `id` (after the settings without it are saved): its keychain entry goes, unless
/// its revoke could not be stored (then the entry is the copy a later start can still revoke).
fn drop_entry(id: &str, queued: bool) {
    if queued {
        let _ = store().delete(&refresh_key(id));
    }
}

/* ---------- pending revokes (desktop-client "Sign out while offline", design.md decision 5) ---------- */

static REVOKING: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

/// Queue a revoke of `refresh` (keychain, else memory while the app runs); the revoker runs it.
async fn revoke_later_quiet(
    app: &AppHandle,
    server: &str,
    issuer: &str,
    client_id: &str,
    refresh: String,
) -> bool {
    let shell = app.state::<Shell>().inner().clone();
    {
        let mut s = shell.lock().await;
        let path = s.settings_path.clone();
        let queued = s.settings.queue_revoke(
            &*store(),
            server,
            issuer,
            client_id,
            &refresh,
            now(),
            &mut new_id,
            &mut |st: &Settings| st.save(&path).is_ok(),
        );
        if queued.is_none() {
            let p = PendingRevoke {
                server: server.into(),
                issuer: issuer.into(),
                client_id: client_id.into(),
                since: now(),
            };
            s.mem_revokes.push((p, refresh));
            return false;
        }
    }
    true
}

/// One pass over every pending revoke.
async fn revoke_pass(app: &AppHandle) {
    let _one = REVOKING.lock().await;
    let shell = app.state::<Shell>().inner().clone();
    let (pending, mem, skip) = {
        let mut s = shell.lock().await;
        (
            s.settings.pending_revokes.clone(),
            std::mem::take(&mut s.mem_revokes),
            s.signin_revokes.clone(),
        )
    };
    let done = session::revoke_pass(&pending, &skip, store(), now()).await;
    if !done.is_empty() {
        let mut s = shell.lock().await;
        for r in &done {
            s.settings.pending_revokes.remove(r);
        }
        save(&s);
    }
    let mut keep = Vec::new();
    for (p, refresh) in mem {
        let m: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
        let _ = m.set("t", &refresh);
        if !session::revoke_pending(&p, m.clone(), "t").await {
            let refresh = m.get("t").ok().flatten().unwrap_or(refresh);
            keep.push((p, refresh));
        }
    }
    shell.lock().await.mem_revokes.extend(keep);
}

/// Background retries: at start and every minute.
fn start_revoker(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        loop {
            revoke_pass(&app).await;
            tokio::time::sleep(Duration::from_secs(60)).await;
        }
    });
}

/* ---------- notifications ---------- */

fn raise_notification(app: &AppHandle, account: &str, ev: &crate::api::EventOut) {
    let d = &ev.data;
    let name = |k: &str| {
        d.get(k)
            .and_then(|p| p.get("name").or(Some(p)))
            .and_then(Value::as_str)
            .unwrap_or("Someone")
            .to_string()
    };
    let amount = d
        .get("amount")
        .map(|a| a.to_string().trim_matches('"').to_string())
        .unwrap_or_default();
    let unit = if d.get("unit").and_then(Value::as_str) == Some("usd") {
        "$"
    } else {
        "%"
    };
    let amt = if unit == "$" {
        format!("${amount}")
    } else {
        format!("{amount}%")
    };
    let n = app.notification();
    let mut b = n.builder().title("KeyConnect");
    b = match ev.type_.as_str() {
        "ask.received" => {
            let account = d
                .get("account_label")
                .and_then(Value::as_str)
                .unwrap_or("your account");
            let mut b = b.body(format!("{} asks for {amt} of {account}", name("asker")));
            if d.get("room_ok").and_then(Value::as_bool) != Some(false) {
                b = b.action_type_id("ask");
            } else {
                b = b.body(format!(
                    "{} asks for {amt} of {account}. {}.",
                    name("asker"),
                    crate::sharing::NO_ROOM
                ));
            }
            b.extra("ask_id", d.get("ask_id").cloned().unwrap_or(Value::Null))
                .extra("amount", amount.clone())
        }
        "ask.answered" if d.get("answer").and_then(Value::as_str) == Some("yes") => {
            let pos = d.get("queue_position").and_then(Value::as_i64).unwrap_or(0);
            let window = d
                .get("window_label")
                .and_then(Value::as_str)
                .unwrap_or("week");
            // the server's text names the account ("You get 20% of 'Work' (Claude) every week. ...")
            match d.get("text").and_then(Value::as_str) {
                Some(text) => b.body(format!("{} said yes. {text}", name("owner"))),
                None => b.body(format!(
                    "{} said yes. You get {amt} every {window}. It's number {pos} in your queue.",
                    name("owner")
                )),
            }
        }
        "ask.answered" => b.body(format!("{} said no.", name("owner"))),
        // The click opens the "Sign in again to <name>" sheet for this provider account (desktop-client 9.11).
        "login.expiring" | "login.needed" => b
            .body("A login is about to expire. Click to sign in again.")
            .extra(
                "relogin",
                d.get("account_id").cloned().unwrap_or(Value::Null),
            ),
        "gift.almost_gone" => b.body("Tokens someone gives you are almost gone."),
        "queue.low" | "queue.out" => {
            let Some((title, body)) =
                crate::notify::running_low_text(&ev.type_, &Value::Object(d.clone()))
            else {
                return;
            };
            let kind = if ev.type_ == "queue.low" {
                "low"
            } else {
                "out"
            };
            n.builder().title(title).body(body).action_type_id(kind)
        }
        _ => return,
    };
    // Actions answer with this account's token on its own server, also after a switch.
    let _ = b.extra("account", account.to_string()).show();
}

fn register_notification_actions(app: &AppHandle) {
    use tauri_plugin_notification::{Action, ActionType};
    let n = app.notification();
    // First action is the safe one (macOS drop-down click), titles unique per notification (spike 2.15).
    let _ = n.register_action_types(vec![
        ActionType::builder("ask")
            .actions(vec![
                Action::builder("open", "Open").build(),
                Action::builder("yes", "Yes, give").build(),
                Action::builder("later", "Later").build(),
            ])
            .build(),
        // Running low: Ask opens the popover on the ask picker (desktop-client "Running low notifications").
        ActionType::builder("low")
            .actions(vec![
                Action::builder("ask-pick", "Ask").build(),
                Action::builder("later", "Later").build(),
            ])
            .build(),
        ActionType::builder("out")
            .actions(vec![Action::builder("ask-pick", "Ask").build()])
            .build(),
    ]);
}

/* ---------- updates ---------- */

/// Result of one update check (the periodic check and `--update-check` share it).
enum Updated {
    Nothing,
    /// .deb/.rpm with a newer version offered: show the notice, download nothing.
    Notice,
    Installed(String),
    Failed(String),
}

/// Set for the restart after an update: the new version starts like the login item, without the popover.
const QUIET_START: &str = "KEYCONNECT_QUIET_START";

async fn check_updates(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let Some(api) = shell.lock().await.conn.as_ref().map(|c| c.api.clone()) else {
        return;
    };
    match update(app, &api).await {
        Updated::Notice => {
            notify::add_notice(&mut shell.lock().await.notices, updates::DEB_RPM_NOTICE);
            push_status(app).await;
        }
        Updated::Installed(_) => {
            std::env::set_var(QUIET_START, "1"); // nobody asked for the panel
            app.restart()
        }
        Updated::Nothing | Updated::Failed(_) => {}
    }
}

async fn update(app: &AppHandle, api: &Api) -> Updated {
    use tauri_plugin_updater::UpdaterExt;
    let bundle = tauri::utils::platform::bundle_type()
        .map(|b| format!("{b:?}").to_lowercase())
        .unwrap_or_default();
    if !updates::self_update(&bundle) {
        // .deb/.rpm: tell, never install (needs root; spike 2.15).
        return match api.update_manifest().await {
            Ok(m)
                if updates::evaluate(crate::app_version(), &m.version)
                    == updates::Decision::Install =>
            {
                Updated::Notice
            }
            Ok(_) => Updated::Nothing,
            Err(e) => Updated::Failed(e.to_string()),
        };
    }
    let cfg = match Api::new(api.base(), None).public_config().await {
        Ok(c) => c,
        Err(e) => return Updated::Failed(e.to_string()),
    };
    let updater = url::Url::parse(&cfg.update_manifest_url)
        .map_err(|e| e.to_string())
        .and_then(|endpoint| {
            app.updater_builder()
                .endpoints(vec![endpoint])
                .and_then(|b| b.header(crate::api::APP_HEADER, crate::app_version()))
                .and_then(|b| b.build())
                .map_err(|e| e.to_string())
        });
    let updater = match updater {
        Ok(u) => u,
        Err(e) => return Updated::Failed(e),
    };
    match updater.check().await {
        Ok(Some(u))
            if updates::evaluate(crate::app_version(), &u.version)
                == updates::Decision::Install =>
        {
            // The plugin checks the minisign signature of the download before installing anything.
            match u.download_and_install(|_, _| {}, || {}).await {
                Ok(()) => Updated::Installed(u.version.clone()),
                Err(e) => Updated::Failed(e.to_string()),
            }
        }
        Ok(_) => Updated::Nothing, // never downgrade, even with a valid signature
        Err(e) => Updated::Failed(e.to_string()),
    }
}

/// `--update-check <server>`: one update check with this build's updater against `server`, one JSON line on
/// stdout, exit 0 without restarting (L2 updater tests on real bundles). With `KC_ACCESS_TOKEN` set it then makes
/// one `/api/app/me` call and reports its status (the app still works after a failed update).
fn update_check_arg() -> Option<String> {
    let args: Vec<String> = std::env::args().collect();
    let i = args.iter().position(|a| a == "--update-check")?;
    args.get(i + 1).cloned()
}

async fn update_check(app: &AppHandle, server: &str) {
    let bundle = tauri::utils::platform::bundle_type().map(|b| format!("{b:?}").to_lowercase());
    let (result, detail) = match update(app, &Api::new(server, None)).await {
        Updated::Nothing => ("none", String::new()),
        Updated::Notice => ("notice", updates::DEB_RPM_NOTICE.to_string()),
        Updated::Installed(v) => ("installed", v),
        Updated::Failed(e) => ("failed", e),
    };
    let mut me = Value::Null;
    if let Some(token) = std::env::var("KC_ACCESS_TOKEN")
        .ok()
        .filter(|t| !t.is_empty())
    {
        let r = crate::api::http_client(Some(Duration::from_secs(15)))
            .get(format!("{server}/api/app/me"))
            .header(crate::api::APP_HEADER, crate::app_version())
            .bearer_auth(token)
            .send()
            .await;
        me = r.map_or(json!(0), |r| json!(r.status().as_u16()));
    }
    println!(
        "{}",
        json!({"version": crate::app_version(), "bundle": bundle, "result": result, "detail": detail, "me": me})
    );
    app.exit(0);
}

/* ---------- commands for the bundled view ---------- */

#[tauri::command]
async fn status(app: AppHandle, shell: State<'_, Shell>) -> Result<Status, ()> {
    if smoke() {
        // Startup smoke (desktop-client "Desktop verification split"): the shell started and the bundled view ran
        // its first command under the strict CSP.
        println!("KeyConnect startup ok {}", crate::app_version());
        app.exit(0);
    }
    Ok(status_of(&app, &*shell.lock().await))
}

fn connect_text(e: ConnectError) -> String {
    match e {
        ConnectError::Unusable(why) => why.to_string(),
        ConnectError::Mismatch => config::VERSION_MISMATCH.to_string(),
    }
}

/// Typed address or confirmed link: normalise, read and check `/api/public/config`. The server is kept in memory for
/// the next sign-in and stored on its account only when that sign-in counts; before the first one the address is kept
/// to fill the field again.
#[tauri::command]
async fn check_server(
    app: AppHandle,
    shell: State<'_, Shell>,
    address: String,
) -> Result<Value, String> {
    let server = address::normalise(&address)
        .map_err(|_| "Enter the https address of your KeyConnect server".to_string())?;
    {
        // Quitting before the first sign-in finishes keeps the address for the next start.
        let mut s = shell.lock().await;
        if s.settings.server.is_none() {
            s.settings.typed = Some(server.clone());
            save(&s);
        }
    }
    let d = session::discover(&server).await.map_err(connect_text)?;
    shell.lock().await.target = Some(server.clone());
    push_status(&app).await;
    Ok(json!({"server": server, "host": address::host(&server), "must_update": d.must_update}))
}

/// Browser sign-in. `account`: a row showing "Sign in"; `address`: Add account on another server ("Other server");
/// neither: the server chosen for the next sign-in, else the active (else last used) one. `fresh` asks Keycloak for
/// a login even when the browser is signed in (Add account, rows).
#[tauri::command]
async fn sign_in(
    app: AppHandle,
    shell: State<'_, Shell>,
    fresh: Option<bool>,
    account: Option<String>,
    address: Option<String>,
) -> Result<(), String> {
    let (server, label) = {
        let s = shell.lock().await;
        let server = match (&account, &address) {
            (Some(id), _) => s.settings.accounts.get(id).map(|a| a.server.clone()),
            (None, Some(a)) => Some(
                address::normalise(a)
                    .map_err(|_| "Enter the https address of your KeyConnect server".to_string())?,
            ),
            (None, None) => s
                .target_account
                .as_ref()
                .and_then(|id| s.settings.accounts.get(id))
                .map(|a| a.server.clone())
                .or_else(|| shown_server(&s)),
        };
        (
            server,
            device::effective_label(s.settings.device_label.as_deref(), &device::os_name()),
        )
    };
    let server = server.ok_or("No server")?;
    let _flow = BrowserFlow::start(&app);
    let d = session::discover(&server).await.map_err(connect_text)?;
    let opener = app.clone();
    // The popover would cover the browser's sign-in page: it hides once the browser opens (the view and its state stay)
    // and `BrowserFlow`'s drop brings it back when the sign-in ends.
    let open = move |url: String| {
        opener
            .opener()
            .open_url(url, None::<&str>)
            .map_err(|e| e.to_string())?;
        dismiss(&opener);
        Ok(())
    };
    // A link's account showing "Sign in" is the row this sign-in fills (desktop-client "A failed switch keeps the
    // current account").
    let row = match (&account, &address) {
        (None, None) => shell.lock().await.target_account.clone(),
        _ => None,
    };
    let account = account.or(row.clone());
    // One sign-in at a time: a new one cancels the one waiting in the browser.
    if let Some(t) = shell.lock().await.signin_task.take() {
        t.abort();
    }
    // The new token is a pending revoke until the sign-in counts (design.md decision 2).
    let r = new_id();
    {
        let mut s = shell.lock().await;
        s.settings.pending_revokes.insert(
            r.clone(),
            PendingRevoke {
                server: server.clone(),
                issuer: d.config.issuer.clone(),
                client_id: d.config.desktop_client_id.clone(),
                since: now(),
            },
        );
        s.signin_revokes.insert(r.clone());
        save(&s);
    }
    let store = store();
    let task = tokio::spawn({
        let (server, cfg, store, key) = (
            server.clone(),
            d.config.clone(),
            store.clone(),
            revoke_key(&r),
        );
        let fresh = fresh.unwrap_or(false) || account.is_some() || row.is_some();
        async move { session::sign_in(&server, &cfg, store, &key, &label, fresh, open).await }
    });
    {
        let mut s = shell.lock().await;
        s.signin_task = Some(task.abort_handle());
        s.signin_row = account.clone();
    }
    let res = task.await;
    let fail = |msg: String| async {
        // Nothing stored: drop the record; a stored token stays queued and the revoker revokes it.
        {
            let mut s = shell.lock().await;
            s.signin_revokes.remove(&r);
            if matches!(store.get(&revoke_key(&r)), Ok(None)) {
                s.settings.pending_revokes.remove(&r);
            }
            // A server typed for this sign-in ("Other server") is not kept; a link's or the wizard's stays for
            // the next try.
            if address.is_some() {
                s.target = None;
            }
            save(&s);
        }
        revoke_pass(&app).await;
        Err(msg)
    };
    let si = match res {
        // A panicking task must end visibly, not look like a cancel (issue #3).
        Err(e) if e.is_panic() => return fail(SIGN_IN_BROKE.into()).await,
        Err(_) => return fail("Sign-in cancelled".into()).await,
        Ok(Err(e)) => {
            return fail(match e {
                SignInError::Port(p) => p.to_string(),
                SignInError::Refused => session::SIGN_IN_REFUSED.into(),
                SignInError::Browser(_) => login::COULD_NOT_START.into(),
                SignInError::Network(_) => session::SIGN_IN_FAILED.into(),
            })
            .await
        }
        Ok(Ok(si)) => si,
    };
    let me = match si.me {
        Ok(me) => me,
        Err(e) => {
            if !si.conn.tokens.remembered() {
                if let Some(t) = si.conn.tokens.forget().await {
                    revoke_later_quiet(
                        &app,
                        &server,
                        &d.config.issuer,
                        &d.config.desktop_client_id,
                        t,
                    )
                    .await;
                }
            }
            let msg = if matches!(e, ApiError::MustUpdate) {
                MUST_UPDATE_TEXT
            } else {
                session::SIGN_IN_FAILED
            };
            return fail(msg.into()).await;
        }
    };
    let c = si.conn;
    // The sign-in counts: store it on its account (desktop-client "A new sign-in replaces the stored session").
    let _one = ACCOUNTS.lock().await;
    let fresh_id = new_id();
    let mut id_once = || fresh_id.clone();
    // Which accounts this sign-in replaces (a dry run): their revokes are queued, with their own server values,
    // before the settings without them are saved (design 5 order).
    let (preview, replaced) = {
        let s = shell.lock().await;
        let before = s.settings.accounts.clone();
        let mut probe = s.settings.clone();
        let up = probe.upsert_account(
            &server,
            &d.config.issuer,
            &d.config.desktop_client_id,
            &me.user_id,
            &me.name,
            account.as_deref(),
            now(),
            &mut id_once,
        );
        let mut replaced = Vec::new();
        for id in up
            .existed
            .then(|| up.id.clone())
            .into_iter()
            .chain(up.merged.clone())
        {
            if let Some(a) = before.get(&id) {
                replaced.push((id, a.clone()));
            }
        }
        (up, replaced)
    };
    {
        // The live connection of the replaced account stops now: its stream must not act on the new session.
        let mut s = shell.lock().await;
        if s.conn.as_ref().is_some_and(|c| c.account == preview.id) {
            if let Some(t) = s.events_task.take() {
                t.abort();
            }
            s.conn = None;
        }
    }
    let mut queued = Vec::new();
    for (id, acc) in &replaced {
        queued.push((id.clone(), retire(&app, id, acc).await));
    }
    let up = {
        let mut s = shell.lock().await;
        let up = s.settings.upsert_account(
            &server,
            &d.config.issuer,
            &d.config.desktop_client_id,
            &me.user_id,
            &me.name,
            account.as_deref(),
            now(),
            &mut id_once,
        );
        save(&s);
        up
    };
    for (id, q) in queued {
        // The replaced account's own entry is overwritten by `rekey` below; a merged row's goes.
        if id != up.id {
            drop_entry(&id, q);
        }
    }
    if !c.tokens.rekey(&refresh_key(&up.id)).await {
        // Not stored: the replaced token must not stay under the account's entry (its revoke is queued).
        let _ = store.delete(&refresh_key(&up.id));
    }
    {
        let mut s = shell.lock().await;
        s.settings.pending_revokes.remove(&r);
        s.signin_revokes.remove(&r);
        s.target = None;
        s.target_account = None;
        s.link_who = None; // this account was chosen just now
        if c.tokens.remembered() {
            s.notices.retain(|m| m != tokens::KEYCHAIN_UNREADABLE);
        } else {
            notify::add_notice(&mut s.notices, tokens::NOT_REMEMBERED);
        }
        save(&s);
    }
    if d.must_update {
        c.api.set_must_update();
    }
    attach(
        &app,
        Conn {
            account: up.id,
            gen: 0,
            server,
            api: c.api,
            must_update: d.must_update,
            features: d.config.features,
        },
    )
    .await;
    Ok(())
}

/// Tap on an account row: switch to it. `{"signin": true}`: its stored session is gone, the view starts its
/// sign-in; an error text: the account cannot be used now (version mismatch), the current one stays.
#[tauri::command]
async fn switch_account(
    app: AppHandle,
    shell: State<'_, Shell>,
    id: String,
) -> Result<Value, String> {
    if shell
        .lock()
        .await
        .conn
        .as_ref()
        .is_some_and(|c| c.account == id)
    {
        return Ok(json!({"ok": true}));
    }
    let r = connect_account(&app, &id).await;
    push_status(&app).await;
    match r {
        Ok(()) => Ok(json!({"ok": true})),
        Err(e) if e == "signin" => Ok(json!({"signin": true})),
        Err(e) => Err(e),
    }
}

/// "Remove account" for a row showing "Sign in" (desktop-client "Remove an account that cannot sign in"): its
/// sign-in in the browser is cancelled and the row leaves at once.
#[tauri::command]
async fn remove_account(app: AppHandle, shell: State<'_, Shell>, id: String) -> Result<(), String> {
    let _one = ACCOUNTS.lock().await;
    let acc = {
        let s = shell.lock().await;
        match s.settings.accounts.get(&id) {
            None => return Ok(()),
            Some(a) if !a.ended || s.conn.as_ref().is_some_and(|c| c.account == id) => {
                return Err("Switch to it and sign out instead".into())
            }
            Some(a) => a.clone(),
        }
    };
    // Its own sign-in in the browser (if any) is cancelled, not another row's.
    {
        let mut s = shell.lock().await;
        if s.signin_row.as_deref() == Some(id.as_str()) {
            if let Some(t) = s.signin_task.take() {
                t.abort();
            }
        }
    }
    // Such a row holds no token; one still in the keychain (it was unreadable before) is revoked to be safe.
    let queued = retire(&app, &id, &acc).await;
    {
        let mut s = shell.lock().await;
        s.settings.remove_account(&id);
        save(&s);
    }
    drop_entry(&id, queued);
    push_status(&app).await;
    Ok(())
}

/// "KeyConnect on this computer" on the first-run Server step: the fixed local origin, or null.
#[tauri::command]
async fn local_server() -> Option<String> {
    crate::local::probe().await
}

#[tauri::command]
async fn sign_in_cancel(shell: State<'_, Shell>) -> Result<(), ()> {
    if let Some(t) = shell.lock().await.signin_task.take() {
        t.abort();
    }
    Ok(())
}

#[tauri::command]
async fn rerun_setup(app: AppHandle, shell: State<'_, Shell>) -> Result<(), ()> {
    {
        let mut s = shell.lock().await;
        s.settings.setup_done = false;
        s.target = None;
        s.target_account = None;
        save(&s);
    }
    push_status(&app).await;
    Ok(())
}

/// Sign out of the active account: it leaves the list; its session is revoked now or, offline, later (also after a
/// restart). Other accounts keep their sessions (desktop-client "Settings without keys or admin", "Sign out while
/// offline").
#[tauri::command]
async fn sign_out(
    app: AppHandle,
    shell: State<'_, Shell>,
    account: Option<String>,
) -> Result<(), ()> {
    {
        let _one = ACCOUNTS.lock().await;
        let gone = {
            let mut s = shell.lock().await;
            // The account the user saw: after a switch that finished meanwhile, nothing is signed out.
            if account.is_some() && s.conn.as_ref().map(|c| &c.account) != account.as_ref() {
                drop(s);
                push_status(&app).await;
                return Ok(());
            }
            if let Some(t) = s.events_task.take() {
                t.abort();
            }
            s.footer = None;
            s.waiting = 0;
            let conn = s.conn.take();
            conn.and_then(|c| {
                s.settings
                    .accounts
                    .get(&c.account)
                    .cloned()
                    .map(|a| (c.account, a))
            })
        };
        if let Some((id, acc)) = gone {
            // Order (design 5): stop the session, queue its revoke, then remove the account and its entry.
            let queued = retire(&app, &id, &acc).await;
            {
                let mut s = shell.lock().await;
                s.settings.remove_account(&id);
                s.settings.signed_out();
                s.target = None;
                s.target_account = None;
                save(&s);
            }
            drop_entry(&id, queued);
        }
    }
    push_status(&app).await;
    let app2 = app.clone();
    tauri::async_runtime::spawn(async move { revoke_pass(&app2).await });
    Ok(())
}

/// `/api/app/*` for the view, with the app's bearer token and version header.
#[tauri::command]
async fn api(
    shell: State<'_, Shell>,
    method: String,
    path: String,
    body: Option<Value>,
) -> Result<Value, Value> {
    let api = shell
        .lock()
        .await
        .conn
        .as_ref()
        .map(|c| c.api.clone())
        .ok_or(json!({"status": 401, "message": "Signed out"}))?;
    api.proxy(&method, &path, body)
        .await
        .map_err(|e| err_text(&e))
}

/// Connect a provider account (`login::provider_login`); errors become `{message}` for the view.
#[tauri::command]
async fn connect_login(
    app: AppHandle,
    shell: State<'_, Shell>,
    body: Value,
    device_code: Option<bool>,
) -> Result<Value, Value> {
    let api = shell
        .lock()
        .await
        .conn
        .as_ref()
        .map(|c| c.api.clone())
        .ok_or(json!({"status": 401}))?;
    stop_page_login(&shell).await;
    let _flow = BrowserFlow::start(&app);
    let open = |url: &str| {
        // The view offers "Open browser" again and "Copy sign-in link" (a private window for another account).
        let _ = app.emit("kc://login-url", url);
        app.opener()
            .open_url(url, None::<&str>)
            .map_err(|e| e.to_string())
    };
    login::provider_login(&api, body, open)
        .await
        .map_err(|e| login_error(e, device_code.unwrap_or(false)))
}

fn login_error(e: login::ProviderLoginError, device_code: bool) -> Value {
    match e {
        login::ProviderLoginError::Api(e) => err_text(&e),
        login::ProviderLoginError::CouldNotStart => json!({"message": login::COULD_NOT_START}),
        login::ProviderLoginError::PortBusy(busy) => login::port_busy_state(&busy, device_code),
        login::ProviderLoginError::TimedOut => {
            json!({"message": "Sign-in timed out, start again"})
        }
    }
}

/// End the page's sign-in in flight and wait until its port is free.
async fn stop_page_login(shell: &Shell) {
    let Some(task) = shell.lock().await.page_login.take() else {
        return;
    };
    task.abort();
    while !task.is_finished() {
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
}

/// Answer to "Sign in to <provider>?" (desktop-client "Sign-in started on the website"). Yes: the provider's page
/// opens, its redirect goes to the server this app is signed in to, which is the one the link names. The browser page
/// and the website show the result, so the popover stays away.
#[tauri::command]
async fn answer_signin(app: AppHandle, shell: State<'_, Shell>, yes: bool) -> Result<Value, Value> {
    let here = {
        let mut s = shell.lock().await;
        let conn = s.conn.clone();
        let current = conn.as_ref().map(|c| c.server.as_str());
        let link = s.signin_link.answer(current, Instant::now());
        link.zip(conn.map(|c| c.api))
    };
    push_status(&app).await;
    if !yes {
        return Ok(json!({}));
    }
    let (link, api) =
        here.ok_or(json!({"message": "This sign-in expired. Start again on the website."}))?;
    stop_page_login(&shell).await;
    let task = tokio::spawn(async move {
        let open = |url: &str| {
            app.opener()
                .open_url(url, None::<&str>)
                .map_err(|e| e.to_string())?;
            dismiss(&app);
            Ok(())
        };
        login::page_login(&api, &link.login, open).await
    });
    shell.lock().await.page_login = Some(task.abort_handle());
    match task.await {
        Ok(r) => r.map_err(|e| login_error(e, false)),
        Err(_) => Ok(json!({"status": "cancelled"})), // a newer sign-in took its place
    }
}

#[tauri::command]
async fn set_device_label(shell: State<'_, Shell>, label: String) -> Result<(), String> {
    device::validate_label(&label).map_err(|_| "Use 64 characters or fewer".to_string())?;
    let mut s = shell.lock().await;
    s.settings.device_label = Some(label).filter(|l| !l.trim().is_empty());
    save(&s);
    Ok(())
}

#[tauri::command]
async fn set_theme(app: AppHandle, shell: State<'_, Shell>, theme: String) -> Result<(), ()> {
    apply_theme(&app, Some(&theme));
    let mut s = shell.lock().await;
    s.settings.theme = Some(theme);
    save(&s);
    Ok(())
}

/// Escape in the view (desktop-client "Popover look per platform").
#[tauri::command]
fn hide(app: AppHandle) {
    dismiss(&app);
}

#[tauri::command]
fn set_autostart(app: AppHandle, on: bool) -> Result<(), String> {
    let l = app.autolaunch();
    if on { l.enable() } else { l.disable() }.map_err(|e| e.to_string())
}

/// Web client pages (`metrics`, `api-access`), a provider's device-code page or sign-in link (https only).
#[tauri::command]
fn open_page(app: AppHandle, page: String, url: Option<String>) {
    match (page.as_str(), url) {
        ("device" | "login", Some(u)) => {
            if let Ok(u) = login::check_authorize_url(&u) {
                let _ = app.opener().open_url(u.as_str(), None::<&str>);
            }
        }
        _ => open_web(&app, &page),
    }
}

#[tauri::command]
async fn dismiss_notice(app: AppHandle, shell: State<'_, Shell>, text: String) -> Result<(), ()> {
    shell.lock().await.notices.retain(|n| *n != text);
    push_status(&app).await;
    Ok(())
}

/// Answer to "Connect to <host>?" / "Switch to <host>?" / "You're signed in as Nora here" (desktop-client "Switching to another server"). No: nothing
/// changes and the host is never contacted. Yes with `account` (or the only account there): switch to it;
/// otherwise `{"signin": server}`: the view starts the sign-in there, the current account stays active meanwhile.
#[tauri::command]
async fn answer_link(
    app: AppHandle,
    shell: State<'_, Shell>,
    yes: bool,
    account: Option<String>,
) -> Result<Value, String> {
    // "You're signed in as Nora here" (`other_person`): asked only while no link waits; its yes means their account.
    let (pending, person) = {
        let mut s = shell.lock().await;
        let person = other_person(&s);
        let pending = s.pending_link.take();
        let person = person.filter(|_| pending.is_none());
        let who = if person.is_some() || !yes || account.is_some() {
            s.link_who.take()
        } else {
            None
        };
        let server = pending.or(who.filter(|_| person.is_some()).map(|w| w.0));
        (server, person)
    };
    let Some(server) = pending else {
        push_status(&app).await;
        return Ok(json!({}));
    };
    if !yes {
        shell.lock().await.signin_link.clear();
        push_status(&app).await;
        return Ok(json!({}));
    }
    let (pick, signed_in) = {
        let s = shell.lock().await;
        let on: Vec<String> = s
            .settings
            .ordered()
            .into_iter()
            .filter(|(_, a)| a.server == server)
            .map(|(id, _)| id.clone())
            .collect();
        let pick = match &person {
            Some(p) => p["accounts"][0]["id"].as_str().map(str::to_string),
            None => account
                .filter(|a| on.contains(a))
                .or_else(|| (on.len() == 1).then(|| on[0].clone())),
        };
        (pick, s.conn.is_some())
    };
    if let Some(id) = pick {
        let r = switch_account(app, shell.clone(), id.clone()).await?;
        if r.get("signin").is_some() {
            // Its session is gone: the view starts that row's sign-in on that server.
            let mut s = shell.lock().await;
            s.target = Some(server.clone());
            s.target_account = Some(id.clone());
            return Ok(json!({"signin": server, "account": id}));
        }
        return Ok(r);
    }
    shell.lock().await.target = Some(server.clone());
    push_status(&app).await;
    if !signed_in {
        let _ = app.emit("kc://go", "signin");
    }
    Ok(json!({"signin": server}))
}

#[tauri::command]
fn quit(app: AppHandle) {
    app.exit(0);
}

/// Start-up conversion and resume are done: links (also the one that launched the app) act only after them.
static STARTED: AtomicBool = AtomicBool::new(false);

fn on_link(app: &AppHandle, urls: Vec<url::Url>) {
    let shell = app.state::<Shell>().inner().clone();
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        while !STARTED.load(Ordering::SeqCst) {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        for u in urls {
            let signin = deeplink::parse_signin(u.as_str()).ok();
            let server = match &signin {
                Some(l) => l.server.clone(),
                None => match deeplink::parse(u.as_str()) {
                    Ok(server) => server,
                    Err(_) => continue,
                },
            };
            // Read by the package checks (.github/scripts). The host only: a link may carry more.
            println!("keyconnect:// link for {}", address::host(&server));
            let next = {
                let mut s = shell.lock().await;
                let s = &mut *s;
                s.link_who = deeplink::who(u.as_str()).map(|w| (server.clone(), w));
                let current = s.conn.as_ref().map(|c| c.server.as_str());
                let used = &s.settings.used_servers;
                let next = s
                    .signin_link
                    .receive(&server, signin, current, used, Instant::now());
                next.map_err(|note| notify::add_notice(&mut s.notices, &note))
            };
            let Ok(next) = next else {
                push_status(&app).await;
                show_placed(&app).await;
                continue;
            };
            if next == deeplink::Next::Nothing {
                push_status(&app).await;
                show(&app, None);
                continue;
            }
            match next {
                deeplink::Next::Nothing => {}
                deeplink::Next::Connect => {
                    // No account active, a used server: switch to its one account without asking; several are
                    // listed; none: sign-in there (desktop-client "Open in app link needs confirmation").
                    let on: Vec<(String, bool)> = {
                        let s = shell.lock().await;
                        s.settings
                            .ordered()
                            .into_iter()
                            .filter(|(_, a)| a.server == server)
                            .map(|(id, a)| (id.clone(), a.ended))
                            .collect()
                    };
                    match on.as_slice() {
                        [] => {
                            shell.lock().await.target = Some(server);
                            let _ = app.emit("kc://go", "signin");
                        }
                        [(id, _)] => match connect_account(&app, id).await {
                            Ok(()) => {}
                            Err(e) => {
                                let mut s = shell.lock().await;
                                if e != "signin" {
                                    notify::add_notice(&mut s.notices, &e);
                                }
                                s.target = Some(server);
                                s.target_account = Some(id.clone());
                                drop(s);
                                let _ = app.emit("kc://go", "signin");
                            }
                        },
                        _ => shell.lock().await.pending_link = Some(server),
                    }
                }
                _ => shell.lock().await.pending_link = Some(server),
            }
            push_status(&app).await;
            show_placed(&app).await;
        }
    });
}

/// Linux AppImage: nothing installed it, so it registers `keyconnect://` itself, again after the file moved. Without
/// the xdg tools links do not work and the app starts all the same.
fn register_appimage_links(app: &AppHandle) {
    if !LINUX {
        return;
    }
    let Ok(exe) = tauri::utils::platform::current_exe() else {
        return;
    };
    let Some(appimage) = deeplink::appimage_target(
        std::env::var_os("APPIMAGE").map(Into::into),
        std::env::var_os("APPDIR").map(Into::into),
        &exe,
        std::path::Path::new("/usr/share/applications/KeyConnect.desktop"),
    ) else {
        return;
    };
    let (Ok(data), Ok(own), Some(name)) = (
        app.path().data_dir(),
        app.path().app_data_dir(),
        exe.file_name().and_then(|n| n.to_str()),
    ) else {
        return;
    };
    // The plugin's file name.
    let entry = data
        .join("applications")
        .join(format!("{name}-handler.desktop"));
    let current =
        std::fs::read_to_string(&entry).is_ok_and(|e| deeplink::entry_opens(&e, &appimage));
    if current && app.deep_link().is_registered("keyconnect").unwrap_or(false) {
        return;
    }
    if let Err(e) = app.deep_link().register("keyconnect") {
        println!("keyconnect:// links are not registered: {e}"); // stdout, whole lines: the package checks read it
    }
    // The plugin writes the entry before it asks the xdg tools, so it gets its command and icon either way.
    let icon = own.join("icon.png");
    let Some(text) = std::fs::read_to_string(&entry)
        .ok()
        .and_then(|e| deeplink::dress_entry(&e, &appimage, &icon))
    else {
        return;
    };
    let saved = std::fs::create_dir_all(&own)
        .and_then(|()| std::fs::write(&icon, include_bytes!("../icons/128x128.png")))
        .and_then(|()| std::fs::write(&entry, text));
    if let Err(e) = saved {
        eprintln!("keyconnect:// entry is incomplete: {e}");
    }
}

/// First start: the server named by the installer. Shown only; nothing is contacted before the user's click.
async fn suggest(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    if knows_server(&*shell.lock().await) {
        return;
    }
    // Linux desktops without XDG user folders still download to ~/Downloads.
    let path = app.path();
    let downloads = path
        .download_dir()
        .or_else(|_| path.home_dir().map(|h| h.join("Downloads")))
        .ok();
    let find = tauri::async_runtime::spawn_blocking(move || crate::origin::find(downloads));
    if let Ok(Ok(found)) = tokio::time::timeout(Duration::from_secs(5), find).await {
        // Read by the package checks (.github/scripts); "none" proves the lookup ran.
        let host = found.as_deref().map(crate::address::host);
        println!(
            "server address from the installer's name: {}",
            host.as_deref().unwrap_or("none")
        );
        shell.lock().await.suggested = found;
    }
}

/* ---------- app ---------- */

/// Tray icon: the KeyConnect key (`assets/brand/generate.sh`); macOS a template image the menu bar tints.
fn tray_icon() -> tauri::Result<tauri::image::Image<'static>> {
    tauri::image::Image::from_bytes(if cfg!(target_os = "macos") {
        include_bytes!("../icons/tray-template@2x.png").as_slice()
    } else {
        include_bytes!("../icons/tray-32.png").as_slice()
    })
}

/// `--smoke`: start, show the view, exit 0 once the view asked for its status (release workflow startup smoke).
fn smoke() -> bool {
    std::env::args().any(|a| a == "--smoke")
}

/// Linux: GNOME panel decision before GTK starts. GTK cannot place windows under Wayland, so a GNOME Wayland session
/// with XWayland runs on X11 (`GDK_BACKEND=x11`, unless the user set `GDK_BACKEND`); without XWayland the panel
/// opens centred.
fn linux_start() {
    if !LINUX {
        return;
    }
    let var = |k: &str| std::env::var(k).ok().filter(|v| !v.is_empty());
    let look = placement::linux_look(
        &var("XDG_CURRENT_DESKTOP").unwrap_or_default(),
        var("WAYLAND_DISPLAY").is_some(),
        var("DISPLAY").is_some(),
        var("GDK_BACKEND").as_deref(),
    );
    if look.force_x11 {
        std::env::set_var("GDK_BACKEND", "x11");
    }
    let _ = LINUX_LOOK.set(look);
}

pub fn run() {
    linux_start();
    let builder = tauri::Builder::default();
    // Must be first: a second launch with a keyconnect:// link hands it to the running app.
    #[cfg(any(target_os = "linux", target_os = "windows"))]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
        show(app, None)
    }));
    #[cfg(any(target_os = "linux", target_os = "windows"))]
    let builder = builder.plugin(tauri_plugin_positioner::init());
    #[cfg(target_os = "macos")]
    let builder = builder
        .plugin(tauri_plugin_nspopover::init())
        // Instead of Tauri's own reload, which has no limit and no log line.
        .on_web_content_process_terminate(|w| web_process_ended(w.app_handle(), "WebKit"));
    builder
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            Some(vec!["--background"]),
        ))
        .invoke_handler(tauri::generate_handler![
            status,
            check_server,
            sign_in,
            sign_in_cancel,
            local_server,
            rerun_setup,
            sign_out,
            switch_account,
            remove_account,
            api,
            connect_login,
            set_device_label,
            set_theme,
            hide,
            set_autostart,
            open_page,
            dismiss_notice,
            answer_link,
            answer_signin,
            quit
        ])
        .setup(|app| {
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory); // menu bar only, no dock window
            if let Some(server) = update_check_arg() {
                let h = app.handle().clone();
                tauri::async_runtime::spawn(async move { update_check(&h, &server).await });
                return Ok(());
            }
            let path = app.path().app_config_dir()?.join("settings.json");
            let shared = Shared {
                settings: Settings::load(&path),
                settings_path: path,
                ..Default::default()
            };
            let theme = shared.settings.theme.clone();
            app.manage::<Shell>(Arc::new(Mutex::new(shared)));

            let handle = app.handle().clone();
            register_notification_actions(&handle);
            let h = handle.clone();
            let _ = app.notification().on_action(move |performed| {
                let h = h.clone();
                let action = performed.action_id().to_string();
                let extra = performed
                    .notification()
                    .map(|n| n.extra().clone())
                    .unwrap_or_default();
                tauri::async_runtime::spawn(async move {
                    on_notification_action(&h, &action, extra).await
                });
            });

            // Gated until the first status (resume) knows the server and the setup state.
            let menu = build_menu(&handle, None, 0, false)?;
            let tray = TrayIconBuilder::with_id(TRAY_ID)
                .icon(tray_icon()?)
                .icon_as_template(cfg!(target_os = "macos"))
                .menu(&menu)
                .show_menu_on_left_click(LINUX)
                .on_menu_event(|app, e| on_menu(app, e.id().as_ref()))
                .on_tray_icon_event(|tray, e| {
                    let app = tray.app_handle();
                    #[cfg(any(target_os = "linux", target_os = "windows"))]
                    tauri_plugin_positioner::on_tray_event(app, &e);
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = e
                    {
                        if is_shown(app) {
                            dismiss(app);
                        } else {
                            show(app, None);
                        }
                    }
                })
                .build(app);
            if tray.is_err() {
                // No tray host (e.g. stock GNOME without AppIndicator): open the window instead (spike 2.15).
                show(&handle, None);
            }

            if let Some(w) = popover(&handle) {
                #[cfg(any(target_os = "linux", target_os = "windows"))]
                watch_web_process(&handle, &w);
                // macOS: the view moves into a native NSPopover at the menu-bar icon (its material is behind).
                #[cfg(target_os = "macos")]
                if tray.is_ok() {
                    use tauri_plugin_nspopover::{ToPopoverOptions, WindowExt as _};
                    w.to_popover(ToPopoverOptions {
                        is_fullsize_content: false,
                    });
                    NSPOPOVER.store(true, Ordering::SeqCst);
                    TRANSLUCENT.store(true, Ordering::SeqCst);
                }
                #[cfg(target_os = "windows")]
                TRANSLUCENT.store(apply_backdrop(&w), Ordering::SeqCst);
                apply_theme(&handle, theme.as_deref());
                let w2 = w.clone();
                // Blur hides the Windows flyout and the GNOME panel (the macOS NSPopover is transient by itself).
                w.on_window_event(move |e| match e {
                    tauri::WindowEvent::Focused(false)
                        if (cfg!(target_os = "windows") || gnome())
                            && !BROWSER_FLOW.load(Ordering::SeqCst) =>
                    {
                        let _ = w2.hide();
                    }
                    tauri::WindowEvent::CloseRequested { api, .. } => {
                        api.prevent_close();
                        let _ = w2.hide();
                    }
                    _ => {}
                });
            }

            let h = handle.clone();
            tauri::async_runtime::spawn_blocking(move || register_appimage_links(&h));

            let h = handle.clone();
            app.deep_link().on_open_url(move |e| on_link(&h, e.urls()));
            if let Ok(Some(urls)) = app.deep_link().get_current() {
                on_link(&handle, urls);
            }

            let h = handle.clone();
            tauri::async_runtime::spawn(async move {
                resume(&h).await;
                suggest(&h).await;
                STARTED.store(true, Ordering::SeqCst);
                push_status(&h).await;
                let args: Vec<String> = std::env::args().collect();
                let updated = std::env::var_os(QUIET_START).is_some();
                std::env::remove_var(QUIET_START);
                if smoke() {
                    show(&h, None);
                } else if placement::open_at_start(&args) && !updated {
                    show_placed(&h).await;
                }
                // Update check every 6 hours.
                loop {
                    tokio::time::sleep(Duration::from_secs(6 * 3600)).await;
                    check_updates(&h).await;
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while running KeyConnect")
        .run(|_app, _event| {
            // macOS: opening the app again reaches the running one (Linux and Windows: the single-instance plugin).
            #[cfg(target_os = "macos")]
            if let tauri::RunEvent::Reopen { .. } = _event {
                show(_app, None);
            }
        });
}

/// A "needs login" notification's click: the view's `kc://go` target "relogin:<provider account id>".
fn relogin_screen(extra: &std::collections::HashMap<String, Value>) -> Option<String> {
    extra
        .get("relogin")
        .and_then(Value::as_str)
        .filter(|id| !id.is_empty())
        .map(|id| format!("relogin:{id}"))
}

/// Notification buttons: "Yes, give" answers on the server (which re-checks the room); Open shows the Asks tab.
async fn on_notification_action(
    app: &AppHandle,
    action: &str,
    extra: std::collections::HashMap<String, Value>,
) {
    match action {
        "yes" => {
            let shell = app.state::<Shell>().inner().clone();
            // The notification's own account (its token, its server), also after a switch.
            let own = extra
                .get("account")
                .and_then(Value::as_str)
                .map(str::to_string);
            let api = match own {
                Some(id) => {
                    let _one = ACCOUNTS.lock().await;
                    account_conn(app, &id).await.ok().map(|c| c.api)
                }
                None => shell.lock().await.conn.as_ref().map(|c| c.api.clone()),
            };
            let Some(api) = api else {
                return;
            };
            let ask_id = extra
                .get("ask_id")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            let amount = extra.get("amount").cloned();
            let body = crate::api::AskAnswer {
                answer: "yes".into(),
                amount,
            };
            match api.answer_ask(&ask_id, &body).await {
                Ok(_) => reload(app).await,
                Err(_) => {
                    let _ = app
                        .notification()
                        .builder()
                        .title("KeyConnect")
                        .body(crate::sharing::NO_ROOM)
                        .show();
                }
            }
        }
        "later" => {}
        "ask-pick" => show(app, Some("ask")),
        _ => match relogin_screen(&extra) {
            Some(screen) => show(app, Some(&screen)),
            None => show(app, Some("requests")),
        },
    }
}

#[cfg(test)]
mod relogin_tests {
    use super::relogin_screen;
    use serde_json::{json, Value};
    use std::collections::HashMap;

    #[test]
    fn needs_login_click_opens_the_relogin_sheet() {
        let extra: HashMap<String, Value> = [("relogin".to_string(), json!("a1"))].into();
        assert_eq!(relogin_screen(&extra).as_deref(), Some("relogin:a1"));
    }

    #[test]
    fn other_notifications_keep_their_screen() {
        assert_eq!(relogin_screen(&HashMap::new()), None);
        let empty: HashMap<String, Value> = [("relogin".to_string(), Value::Null)].into();
        assert_eq!(relogin_screen(&empty), None);
    }
}
