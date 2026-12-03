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
    /// The setup wizard reached Done on this computer once; Sign out never clears it, so a later sign-in skips
    /// the Notifications and Background steps (keep-server-on-sign-in).
    pub onboarded: bool,
    /// `system`, `light`, `dark` or `contrast`.
    pub theme: Option<String>,
    /// Last processed app event id (SSE resume).
    pub last_event_id: i64,
}

impl Settings {
    pub fn load(path: &Path) -> Self {
        let mut s: Self = std::fs::read(path)
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default();
        // Installs from before the flag that finished setup are onboarded.
        s.onboarded |= s.setup_done;
        s
    }

    /// Done on the Background step.
    pub fn finished_setup(&mut self) {
        self.setup_done = true;
        self.onboarded = true;
    }

    /// Sign out: the app needs a sign-in again; server, theme, device label and onboarding stay.
    pub fn signed_out(&mut self) {
        self.setup_done = false;
    }

    /// A sign-in completed: an onboarded app goes straight to Accounts, a first run continues the wizard.
    pub fn signed_in(&mut self) {
        if self.onboarded {
            self.setup_done = true;
        }
    }

    /// After a sign-in (or a start that read the server's checked config): remember the server, its issuer and
    /// desktop client id, and the server as used. Other values stay (desktop-keep-login).
    pub fn remember(&mut self, server: &str, issuer: &str, client_id: &str) {
        self.server = Some(server.into());
        self.issuer = Some(issuer.into());
        self.client_id = Some(client_id.into());
        if !self.used_servers.iter().any(|s| s == server) {
            self.used_servers.push(server.into());
        }
    }

    /// Issuer and client id of `server`, only when both are remembered.
    pub fn remembered_config(&self) -> Option<(String, String)> {
        self.issuer.clone().zip(self.client_id.clone())
    }

    /// The server changes: the previous server's issuer and client id must never be used with the new one.
    pub fn forget_server_config(&mut self) {
        self.issuer = None;
        self.client_id = None;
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
