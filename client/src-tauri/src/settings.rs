//! App settings file in the app config dir. Never holds a token (desktop-client "Token storage").

use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// Connected server origin (`https://host[:port]`).
    pub server: Option<String>,
    /// Keycloak issuer and desktop client id of `server` (from its checked public config), for offline starts.
    pub issuer: Option<String>,
    pub client_id: Option<String>,
    /// Servers confirmed before: an "Open in app" link for them needs no confirmation.
    pub used_servers: Vec<String>,
    /// Settings device label; `None`/empty means the OS computer name.
    pub device_label: Option<String>,
    pub setup_done: bool,
    /// `system`, `light`, `dark` or `contrast`.
    pub theme: Option<String>,
    /// Last processed app event id (SSE resume).
    pub last_event_id: i64,
}

impl Settings {
    pub fn load(path: &Path) -> Self {
        std::fs::read(path)
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let tmp = path.with_extension("json.tmp");
        std::fs::write(&tmp, serde_json::to_vec_pretty(self)?)?;
        std::fs::rename(tmp, path)
    }
}
