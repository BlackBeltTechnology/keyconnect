//! KeyConnect desktop app core (design D15): tray, keychain, OAuth loopback, deep link, updates.

/// App version reported to the server in `X-KeyConnect-App`.
pub fn app_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running KeyConnect");
}
