//! Tauri shell (desktop-client "Background tray app", "Tray menu", "Setup wizard", "System notifications",
//! "App self-update"; spike 2.15). Thin glue: rules live in the other modules, the view in `ui/`.

use crate::api::{Api, ApiError};
use crate::events::{self, Footer, Out};
use crate::session::{self, ConnectError, SignInError};
use crate::settings::Settings;
use crate::tokens::{self, Keychain, SecretStore};
use crate::{address, config, deeplink, device, login, notify, tray, updates};
use serde::Serialize;
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, State, WebviewWindow};
use tauri_plugin_autostart::ManagerExt as _;
use tauri_plugin_deep_link::DeepLinkExt as _;
use tauri_plugin_notification::NotificationExt as _;
use tauri_plugin_opener::OpenerExt as _;
use tokio::sync::Mutex;
use tokio::task::JoinHandle;

const TRAY_ID: &str = "kc";
const LINUX: bool = cfg!(target_os = "linux");

struct Conn {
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
    notices: Vec<String>,
}

type Shell = Arc<Mutex<Shared>>;

fn store() -> Arc<dyn SecretStore> {
    Arc::new(Keychain)
}

fn save(s: &Shared) {
    let _ = s.settings.save(&s.settings_path);
}

#[derive(Serialize)]
struct Status {
    setup: bool,
    server: Option<String>,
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
}

fn status_of(app: &AppHandle, s: &Shared) -> Status {
    let host = s
        .settings
        .server
        .as_deref()
        .map(address::host)
        .unwrap_or_default();
    let footer = if s.conn.is_none() {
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
        match next {
            deeplink::Next::Switch(h) => {
                json!({"kind": "switch", "host": h, "text": format!("Switch to {h}?")})
            }
            deeplink::Next::Confirm(h) => {
                json!({"kind": "confirm", "host": h, "text": format!("Connect to {h}?")})
            }
            _ => Value::Null,
        }
    });
    Status {
        setup: s.conn.is_none() || !s.settings.setup_done,
        server: s.settings.server.clone(),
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
        ApiError::MustUpdate => json!({"status": 426, "message": "KeyConnect must be updated"}),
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
    let server = s.settings.server.clone().unwrap_or_default();
    if let Ok(menu) = build_menu(app, &server, s.waiting) {
        let _ = tray.set_menu(Some(menu));
    }
    // Indicator for waiting asks (title next to the icon where the platform shows one).
    let _ = tray.set_title(if s.waiting > 0 {
        Some(s.waiting.to_string())
    } else {
        None::<String>
    });
    let _ = tray.set_tooltip(Some(if s.waiting > 0 {
        format!("KeyConnect: {} waiting", s.waiting)
    } else {
        "KeyConnect".into()
    }));
}

fn build_menu(app: &AppHandle, server: &str, waiting: usize) -> tauri::Result<Menu<tauri::Wry>> {
    let menu = Menu::new(app)?;
    for item in tray::menu(server, waiting, LINUX) {
        if item.separator_before {
            menu.append(&PredefinedMenuItem::separator(app)?)?;
        }
        menu.append(&MenuItem::with_id(
            app,
            item.id,
            &item.label,
            true,
            None::<&str>,
        )?)?;
    }
    Ok(menu)
}

fn popover(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

/// True while a sign-in or account connection waits for the browser: the popover then stays open when the
/// browser takes focus (it normally hides on blur).
static BROWSER_FLOW: AtomicBool = AtomicBool::new(false);

/// Marks a browser flow for its lifetime; on drop (done, failed or cancelled) the popover comes back to the front.
struct BrowserFlow(AppHandle);

impl BrowserFlow {
    fn start(app: &AppHandle) -> Self {
        BROWSER_FLOW.store(true, Ordering::SeqCst);
        BrowserFlow(app.clone())
    }
}

impl Drop for BrowserFlow {
    fn drop(&mut self) {
        BROWSER_FLOW.store(false, Ordering::SeqCst);
        if let Some(w) = popover(&self.0) {
            let _ = w.show();
            let _ = w.set_focus();
        }
    }
}

/// Show the popover at the tray icon (no `rect` on Linux: a normal window, centred).
fn show(app: &AppHandle, at: Option<tauri::Rect>, screen: Option<&str>) {
    let Some(w) = popover(app) else { return };
    match at {
        Some(rect) if !LINUX => {
            let scale = w.scale_factor().unwrap_or(1.0);
            let pos = rect.position.to_physical::<f64>(scale);
            let size = rect.size.to_physical::<f64>(scale);
            let win = w.outer_size().unwrap_or_default();
            let monitor_h = w
                .current_monitor()
                .ok()
                .flatten()
                .map(|m| m.size().height as f64)
                .unwrap_or(f64::MAX);
            let x = pos.x + size.width / 2.0 - win.width as f64 / 2.0;
            let y = if pos.y < monitor_h / 2.0 {
                pos.y + size.height
            } else {
                pos.y - win.height as f64
            };
            let _ = w.set_position(PhysicalPosition::new(x.max(0.0), y.max(0.0)));
        }
        _ => {
            let _ = w.center();
        }
    }
    let _ = w.show();
    let _ = w.set_focus();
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
            let url = tray::menu(&server, 0, false)
                .into_iter()
                .find(|i| i.id == page)
                .and_then(|i| i.url);
            if let Some(url) = url {
                let _ = app.opener().open_url(url, None::<&str>);
            }
        }
    });
}

fn on_menu(app: &AppHandle, id: &str) {
    match id {
        "open" => show(app, None, None),
        "asks" => show(app, None, Some("requests")),
        "ask" => show(app, None, Some("accounts")),
        "connect" => show(app, None, Some("connect")),
        "settings" => show(app, None, Some("settings")),
        "metrics" | "api-access" => open_web(app, id),
        "quit" => app.exit(0),
        _ => {}
    }
}

/* ---------- connection lifecycle ---------- */

/// Build the connection from the remembered server and keychain token (app start).
async fn resume(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let (server, issuer, client_id) = {
        let s = shell.lock().await;
        (
            s.settings.server.clone(),
            s.settings.issuer.clone(),
            s.settings.client_id.clone(),
        )
    };
    let (Some(server), Some(issuer), Some(client_id)) = (server, issuer, client_id) else {
        return;
    };
    let Some(r) = session::resume(&server, &issuer, &client_id, store()).await else {
        return;
    };
    attach(
        app,
        Conn {
            server,
            api: r.conn.api,
            must_update: r.must_update,
            features: r.features,
        },
    )
    .await;
}

/// Make `conn` current: start the event stream, load asks and notification switches, check for updates.
async fn attach(app: &AppHandle, conn: Conn) {
    let shell = app.state::<Shell>().inner().clone();
    let api = conn.api.clone();
    let last_id = {
        let mut s = shell.lock().await;
        if let Some(t) = s.events_task.take() {
            t.abort();
        }
        s.conn = Some(conn);
        s.footer = Some(Footer::Reconnecting);
        s.settings.last_event_id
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
            on_event(&app2, out).await;
        }
    });
    reload(app).await;
    check_updates(app).await;
}

/// Asks count (tray) and notification switches; the view reloads its own data on `kc://refresh`.
async fn reload(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let Some(api) = shell.lock().await.conn.as_ref().map(|c| c.api.clone()) else {
        return;
    };
    if let Ok(asks) = api.asks().await {
        shell.lock().await.waiting = asks.incoming.iter().filter(|a| a.status == "open").count();
    }
    if let Ok(me) = api.me().await {
        shell.lock().await.prefs = notify::Prefs::from(&me.notifications);
    }
    let _ = app.emit("kc://refresh", ());
    push_status(app).await;
}

async fn on_event(app: &AppHandle, out: Out) {
    let shell = app.state::<Shell>().inner().clone();
    match out {
        Out::Footer(f) => {
            shell.lock().await.footer = Some(f);
            push_status(app).await;
        }
        Out::Resync => reload(app).await,
        Out::SignedOut => {
            forget_session(app).await;
        }
        Out::MustUpdate => {
            if let Some(c) = shell.lock().await.conn.as_mut() {
                c.must_update = true;
            }
            push_status(app).await;
        }
        Out::Event(ev) => {
            {
                let mut s = shell.lock().await;
                s.settings.last_event_id = ev.id;
                save(&s);
            }
            let prefs = shell.lock().await.prefs.clone();
            if notify::should_notify(&prefs, &ev.type_) {
                raise_notification(app, &ev);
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

/// Session gone (revoked, refresh refused): forget tokens, show the sign-in step.
async fn forget_session(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    {
        let mut s = shell.lock().await;
        if let Some(t) = s.events_task.take() {
            t.abort();
        }
        if let Some(c) = s.conn.take() {
            if let Some(t) = c.api.tokens() {
                t.forget().await;
            }
        }
        s.footer = None;
        s.waiting = 0;
    }
    push_status(app).await;
    let _ = app.emit("kc://go", "signin");
    show(app, None, None);
}

/* ---------- notifications ---------- */

fn raise_notification(app: &AppHandle, ev: &crate::api::EventOut) {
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
            b.body(format!(
                "{} said yes. You get {amt} every {window}. It's number {pos} in your queue.",
                name("owner")
            ))
        }
        "ask.answered" => b.body(format!("{} said no.", name("owner"))),
        "login.expiring" | "login.needed" => {
            b.body("A login is about to expire. Click to sign in again.")
        }
        "gift.almost_gone" => b.body("Tokens someone gives you are almost gone."),
        _ => return,
    };
    let _ = b.show();
}

fn register_notification_actions(app: &AppHandle) {
    use tauri_plugin_notification::{Action, ActionType};
    let n = app.notification();
    // First action is the safe one (macOS drop-down click), titles unique per notification (spike 2.15).
    let _ = n.register_action_types(vec![ActionType::builder("ask")
        .actions(vec![
            Action::builder("open", "Open").build(),
            Action::builder("yes", "Yes, give").build(),
            Action::builder("later", "Later").build(),
        ])
        .build()]);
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

async fn check_updates(app: &AppHandle) {
    let shell = app.state::<Shell>().inner().clone();
    let Some(api) = shell.lock().await.conn.as_ref().map(|c| c.api.clone()) else {
        return;
    };
    match update(app, &api).await {
        Updated::Notice => {
            shell
                .lock()
                .await
                .notices
                .push(updates::DEB_RPM_NOTICE.into());
            push_status(app).await;
        }
        Updated::Installed(_) => app.restart(),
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

/// Typed address or confirmed link: normalise, read and check `/api/public/config`.
#[tauri::command]
async fn check_server(
    app: AppHandle,
    shell: State<'_, Shell>,
    address: String,
) -> Result<Value, String> {
    let server = address::normalise(&address)
        .map_err(|_| "Enter the https address of your KeyConnect server".to_string())?;
    let d = session::discover(&server).await.map_err(|e| match e {
        ConnectError::Unusable => config::SERVER_UNUSABLE.to_string(),
        ConnectError::Mismatch => config::VERSION_MISMATCH.to_string(),
    })?;
    let mut s = shell.lock().await;
    s.settings.server = Some(server.clone());
    s.settings.issuer = Some(d.config.issuer.clone());
    s.settings.client_id = Some(d.config.desktop_client_id.clone());
    if !s.settings.used_servers.contains(&server) {
        s.settings.used_servers.push(server.clone());
    }
    save(&s);
    drop(s);
    push_status(&app).await;
    Ok(json!({"server": server, "host": address::host(&server), "must_update": d.must_update}))
}

#[tauri::command]
async fn sign_in(app: AppHandle, shell: State<'_, Shell>) -> Result<(), String> {
    let (server, label) = {
        let s = shell.lock().await;
        (
            s.settings.server.clone(),
            device::effective_label(s.settings.device_label.as_deref(), &device::os_name()),
        )
    };
    let server = server.ok_or("No server")?;
    let _flow = BrowserFlow::start(&app);
    let d = session::discover(&server)
        .await
        .map_err(|_| config::SERVER_UNUSABLE.to_string())?;
    let opener = app.clone();
    let open = move |url: String| {
        opener
            .opener()
            .open_url(url, None::<&str>)
            .map_err(|e| e.to_string())
    };
    let store = store();
    let task = tokio::spawn({
        let server = server.clone();
        let cfg = d.config.clone();
        async move { session::sign_in(&server, &cfg, store, &label, open).await }
    });
    shell.lock().await.signin_task = Some(task.abort_handle());
    let res = task.await.map_err(|_| "Sign-in cancelled".to_string())?;
    let c = res.map_err(|e| match e {
        SignInError::Port(p) => p.to_string(),
        SignInError::Refused => "Sign-in was refused".into(),
        SignInError::Browser(_) | SignInError::Network(_) => login::COULD_NOT_START.into(),
    })?;
    if !c.tokens.remembered() {
        shell
            .lock()
            .await
            .notices
            .push(tokens::NOT_REMEMBERED.into());
    }
    if d.must_update {
        c.api.set_must_update();
    }
    attach(
        &app,
        Conn {
            server,
            api: c.api,
            must_update: d.must_update,
            features: d.config.features,
        },
    )
    .await;
    Ok(())
}

#[tauri::command]
async fn sign_in_cancel(shell: State<'_, Shell>) -> Result<(), ()> {
    if let Some(t) = shell.lock().await.signin_task.take() {
        t.abort();
    }
    Ok(())
}

#[tauri::command]
async fn finish_setup(app: AppHandle, shell: State<'_, Shell>) -> Result<(), ()> {
    {
        let mut s = shell.lock().await;
        s.settings.setup_done = true;
        save(&s);
    }
    push_status(&app).await;
    Ok(())
}

#[tauri::command]
async fn rerun_setup(app: AppHandle, shell: State<'_, Shell>) -> Result<(), ()> {
    {
        let mut s = shell.lock().await;
        s.settings.setup_done = false;
        save(&s);
    }
    push_status(&app).await;
    Ok(())
}

#[tauri::command]
async fn sign_out(app: AppHandle, shell: State<'_, Shell>) -> Result<(), ()> {
    let conn = {
        let mut s = shell.lock().await;
        if let Some(t) = s.events_task.take() {
            t.abort();
        }
        s.settings.setup_done = false;
        s.footer = None;
        s.waiting = 0;
        save(&s);
        s.conn.take()
    };
    push_status(&app).await;
    if let Some(c) = conn {
        // Tokens are forgotten at once; the revoke retries in the background while offline.
        let _ = session::sign_out(c.api, Duration::from_secs(60)).await;
    }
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
    let _flow = BrowserFlow::start(&app);
    let open = |url: &str| {
        app.opener()
            .open_url(url, None::<&str>)
            .map_err(|e| e.to_string())
    };
    login::provider_login(&api, body, open)
        .await
        .map_err(|e| match e {
            login::ProviderLoginError::Api(e) => err_text(&e),
            login::ProviderLoginError::CouldNotStart => json!({"message": login::COULD_NOT_START}),
            login::ProviderLoginError::PortBusy(busy) => {
                login::port_busy_state(&busy, device_code.unwrap_or(false))
            }
            login::ProviderLoginError::TimedOut => {
                json!({"message": "Sign-in timed out, start again"})
            }
        })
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
async fn set_theme(shell: State<'_, Shell>, theme: String) -> Result<(), ()> {
    let mut s = shell.lock().await;
    s.settings.theme = Some(theme);
    save(&s);
    Ok(())
}

#[tauri::command]
fn set_autostart(app: AppHandle, on: bool) -> Result<(), String> {
    let l = app.autolaunch();
    if on { l.enable() } else { l.disable() }.map_err(|e| e.to_string())
}

/// Web client pages (`metrics`, `api-access`) or a provider's device-code page (https only).
#[tauri::command]
fn open_page(app: AppHandle, page: String, url: Option<String>) {
    match (page.as_str(), url) {
        ("device", Some(u)) => {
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

/// Answer to "Connect to <host>?" / "Switch to <host>?". No: nothing changes and the host is never contacted.
#[tauri::command]
async fn answer_link(app: AppHandle, shell: State<'_, Shell>, yes: bool) -> Result<(), ()> {
    let Some(server) = shell.lock().await.pending_link.take() else {
        return Ok(());
    };
    if yes {
        let switching = shell.lock().await.conn.is_some();
        if switching {
            sign_out(app.clone(), shell.clone()).await?;
        }
        {
            let mut s = shell.lock().await;
            s.settings.server = Some(server);
            s.settings.setup_done = false;
            save(&s);
        }
        let _ = app.emit("kc://go", "signin");
    }
    push_status(&app).await;
    Ok(())
}

#[tauri::command]
fn quit(app: AppHandle) {
    app.exit(0);
}

fn on_link(app: &AppHandle, urls: Vec<url::Url>) {
    let shell = app.state::<Shell>().inner().clone();
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        for u in urls {
            let Ok(server) = deeplink::parse(u.as_str()) else {
                continue;
            };
            let next = {
                let s = shell.lock().await;
                deeplink::decide(
                    &server,
                    s.conn.as_ref().map(|c| c.server.as_str()),
                    &s.settings.used_servers,
                )
            };
            match next {
                deeplink::Next::Nothing => {}
                deeplink::Next::Connect => {
                    let mut s = shell.lock().await;
                    s.settings.server = Some(server);
                    save(&s);
                    drop(s);
                    let _ = app.emit("kc://go", "signin");
                }
                _ => shell.lock().await.pending_link = Some(server),
            }
            push_status(&app).await;
            show(&app, None, None);
        }
    });
}

/* ---------- app ---------- */

/// `--smoke`: start, show the view, exit 0 once the view asked for its status (release workflow startup smoke).
fn smoke() -> bool {
    std::env::args().any(|a| a == "--smoke")
}

pub fn run() {
    let builder = tauri::Builder::default();
    // Must be first: a second launch with a keyconnect:// link hands it to the running app.
    #[cfg(any(target_os = "linux", target_os = "windows"))]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
        show(app, None, None)
    }));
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
            finish_setup,
            rerun_setup,
            sign_out,
            api,
            connect_login,
            set_device_label,
            set_theme,
            set_autostart,
            open_page,
            dismiss_notice,
            answer_link,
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
            let first_run = shared.settings.server.is_none();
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

            let menu = build_menu(&handle, "", 0)?;
            let tray = TrayIconBuilder::with_id(TRAY_ID)
                .icon(app.default_window_icon().cloned().ok_or("no icon")?)
                .menu(&menu)
                .show_menu_on_left_click(LINUX)
                .on_menu_event(|app, e| on_menu(app, e.id().as_ref()))
                .on_tray_icon_event(|tray, e| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        rect,
                        ..
                    } = e
                    {
                        let app = tray.app_handle();
                        match popover(app) {
                            Some(w) if w.is_visible().unwrap_or(false) => {
                                let _ = w.hide();
                            }
                            _ => show(app, Some(rect), None),
                        }
                    }
                })
                .build(app);
            if tray.is_err() {
                // No tray host (e.g. stock GNOME without AppIndicator): open the window instead (spike 2.15).
                show(&handle, None, None);
            }

            if let Some(w) = popover(&handle) {
                let w2 = w.clone();
                w.on_window_event(move |e| match e {
                    tauri::WindowEvent::Focused(false)
                        if !LINUX && !BROWSER_FLOW.load(Ordering::SeqCst) =>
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
            app.deep_link().on_open_url(move |e| on_link(&h, e.urls()));
            if let Ok(Some(urls)) = app.deep_link().get_current() {
                on_link(&handle, urls);
            }

            let h = handle.clone();
            tauri::async_runtime::spawn(async move {
                resume(&h).await;
                push_status(&h).await;
                let shell = h.state::<Shell>().inner().clone();
                let needs_setup = {
                    let s = shell.lock().await;
                    s.conn.is_none() || !s.settings.setup_done
                };
                if first_run || needs_setup || smoke() {
                    show(&h, None, None);
                }
                // Update check every 6 hours.
                loop {
                    tokio::time::sleep(Duration::from_secs(6 * 3600)).await;
                    check_updates(&h).await;
                }
            });
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running KeyConnect");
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
            let Some(api) = shell.lock().await.conn.as_ref().map(|c| c.api.clone()) else {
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
        _ => show(app, None, Some("requests")),
    }
}
