//! Spike 2.15 (throwaway): Tauri 2 tray events, notification actions, runtime updater endpoint.
//! Not product code. Modes via KC_SPIKE_MODE:
//!   update-check : build the updater at runtime with endpoint from KC_SPIKE_SERVER, check, print, exit
//!   update-install: same, then download_and_install (pubkey from KC_SPIKE_PUBKEY)
//!   tray (default): tray icon + menu; logs every TrayIconEvent / MenuEvent to stdout
//!   notify       : tray mode + one notification with two action buttons; logs ActionPerformed
use tauri::{
    menu::{Menu, MenuItem},
    tray::{TrayIconBuilder, TrayIconEvent},
    Manager,
};
use tauri_plugin_notification::{Action, ActionType, NotificationExt};
use tauri_plugin_updater::UpdaterExt;

pub fn run() {
    let mode = std::env::var("KC_SPIKE_MODE").unwrap_or_else(|_| "tray".into());
    tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .plugin({
            let b = tauri_plugin_updater::Builder::new();
            match std::env::var("KC_SPIKE_PUBKEY") {
                Ok(k) => b.pubkey(k).build(),
                Err(_) => b.build(),
            }
        })
        .setup(move |app| {
            if mode.starts_with("update-") {
                let handle = app.handle().clone();
                let install = mode == "update-install";
                tauri::async_runtime::spawn(async move {
                    let code = update_check(&handle, install).await;
                    handle.exit(code);
                });
                return Ok(());
            }
            let open = MenuItem::with_id(app, "open", "Open KeyConnect", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            TrayIconBuilder::with_id("kc")
                .icon(app.default_window_icon().unwrap().clone())
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|_tray, event| {
                    if let TrayIconEvent::Click { button, button_state, .. } = &event {
                        println!("SPIKE tray click button={button:?} state={button_state:?}");
                    } else {
                        println!("SPIKE tray event {event:?}");
                    }
                })
                .on_menu_event(|app, event| {
                    println!("SPIKE menu event id={}", event.id().0);
                    if event.id().0 == "quit" {
                        app.exit(0);
                    }
                })
                .build(app)?;
            println!("SPIKE tray built");
            if mode == "notify" {
                let n = app.notification();
                n.register_action_types(vec![ActionType::builder("ask")
                    .actions(vec![
                        Action::builder("yes", "Yes, give 10%").build(),
                        Action::builder("no", "No thanks").build(),
                    ])
                    .build()])?;
                n.on_action(|performed| {
                    println!("SPIKE notification action id={}", performed.action_id());
                })?;
                n.builder()
                    .id(1)
                    .title("Ana asks for tokens")
                    .body("Ana asks for 10% of Claude Max")
                    .action_type_id("ask")
                    .show()?;
                println!("SPIKE notification shown");
            }
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.hide();
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("spike app failed");
}

/// Runtime updater endpoint: the URL is only known after the user connects to a server.
async fn update_check(app: &tauri::AppHandle, install: bool) -> i32 {
    let server = std::env::var("KC_SPIKE_SERVER").unwrap_or_else(|_| "http://127.0.0.1:8765".into());
    let url: url::Url = format!("{server}/api/app/update/{{{{target}}}}/{{{{arch}}}}/{{{{current_version}}}}?bundle={{{{bundle_type}}}}")
        .parse()
        .unwrap();
    println!("SPIKE endpoint template {url}");
    let mut builder = app.updater_builder();
    if let Ok(target) = std::env::var("KC_SPIKE_TARGET") {
        builder = builder.target(target);
    }
    let updater = match builder
        .endpoints(vec![url])
        .and_then(|b| b.header("X-KeyConnect-App", env!("CARGO_PKG_VERSION")))
        .and_then(|b| b.build())
    {
        Ok(u) => u,
        Err(e) => {
            println!("SPIKE builder error {e}");
            return 2;
        }
    };
    match updater.check().await {
        Ok(Some(update)) => {
            println!(
                "SPIKE update available version={} target={} url={}",
                update.version, update.target, update.download_url
            );
            if !install {
                return 0;
            }
            match update.download_and_install(|_, _| {}, || {}).await {
                Ok(()) => {
                    println!("SPIKE installed ok");
                    0
                }
                Err(e) => {
                    println!("SPIKE install error {e}");
                    3
                }
            }
        }
        Ok(None) => {
            println!("SPIKE no update");
            0
        }
        Err(e) => {
            println!("SPIKE check error {e}");
            1
        }
    }
}
