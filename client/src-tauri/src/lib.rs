//! KeyConnect desktop app core (design D15): tray, keychain, OAuth loopback, deep link, updates.

pub mod address;
pub mod api;
pub mod config;
pub mod deeplink;
pub mod device;
pub mod events;
pub mod keepalive;
pub mod local;
pub mod login;
pub mod loopback;
pub mod notify;
pub mod oidc;
pub mod origin;
pub mod placement;
pub mod session;
pub mod settings;
pub mod sharing;
pub mod shell;
pub mod tokens;
pub mod tray;
pub mod updates;

/// App version reported to the server in `X-KeyConnect-App` and checked against `minAppVersion`: the crate
/// version, or `KC_APP_VERSION` at build time (release stamping; L2 builds 0.9.9 / 0.10.0 / 0.10.1 drivers).
pub fn app_version() -> &'static str {
    match option_env!("KC_APP_VERSION") {
        Some(v) if !v.is_empty() => v,
        _ => env!("CARGO_PKG_VERSION"),
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    shell::run()
}
