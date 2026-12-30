//! App settings file in the app config dir. Never holds a token (desktop-client "Token storage").
//!
//! Accounts (desktop-remember-servers): one per person on a server, keyed by a random local id; the refresh token
//! of an account lives in the keychain under `refresh@<id>`. `server`, `issuer`, `client_id` and `last_event_id`
//! stay as a mirror of the active account (else the last used server), so a save before the one-time conversion
//! keeps them and an older app downgraded onto this file still finds its server (design.md decision 7).

use crate::tokens::SecretStore;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::Path;

/// Keychain entry of an account's refresh token.
pub fn refresh_key(id: &str) -> String {
    format!("refresh@{id}")
}

/// Keychain entry of a pending revoke's refresh token.
pub fn revoke_key(id: &str) -> String {
    format!("revoke@{id}")
}

/// A person signed in on a KeyConnect server.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Account {
    pub server: String,
    /// The server's user id (`/api/app/me`), unknown for an account converted from an older version until online.
    pub user_id: Option<String>,
    pub issuer: Option<String>,
    pub client_id: Option<String>,
    /// Display name; unknown shows "Your account".
    pub name: Option<String>,
    pub last_event_id: i64,
    /// Unix seconds of the last switch to or sign-in of this account (list order).
    pub last_used_at: i64,
    /// Its sign-in ended (refused, revoked, unreadable): the row shows "Sign in" and no token is stored.
    pub ended: bool,
}

/// A refresh token waiting to be revoked; the token itself is in the keychain under `revoke@<id>`.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PendingRevoke {
    pub server: String,
    pub issuer: String,
    pub client_id: String,
    /// Unix seconds it was queued; dropped after 30 days.
    pub since: i64,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// Mirror: the active account's server origin (`https://host[:port]`), else the last used server.
    pub server: Option<String>,
    /// Mirror: issuer and desktop client id of the active account.
    pub issuer: Option<String>,
    pub client_id: Option<String>,
    /// Servers confirmed before: an "Open in app" link for them needs no confirmation.
    pub used_servers: Vec<String>,
    /// Address typed for the first sign-in, until a sign-in counts: only fills the field at the next start.
    pub typed: Option<String>,
    /// Settings device label; `None`/empty means the OS computer name.
    pub device_label: Option<String>,
    pub setup_done: bool,
    /// Someone signed in on this computer once; Sign out never clears it, so a later sign-in needs no Server step
    /// (keep-server-on-sign-in).
    pub onboarded: bool,
    /// `system`, `light`, `dark` or `contrast`.
    pub theme: Option<String>,
    /// Mirror: last processed app event id of the active account (SSE resume).
    pub last_event_id: i64,
    /// 1 once the single sign-in of an older version was converted into accounts.
    pub accounts_v: u32,
    pub active: Option<String>,
    pub accounts: BTreeMap<String, Account>,
    pub pending_revokes: BTreeMap<String, PendingRevoke>,
    /// The file could not be parsed at load and was moved aside (`settings.json.bad`).
    #[serde(skip)]
    pub unreadable: bool,
}

/// Result of a sign-in that counted (`Settings::upsert_account`).
#[derive(Debug, PartialEq)]
pub struct Upsert {
    pub id: String,
    /// The account existed before: its previous session is to be revoked.
    pub existed: bool,
    /// Another row of the same person on the same server merged into `id`: its session is to be revoked.
    pub merged: Option<String>,
}

/// Whose the website's "Open in app" link is, compared with the active account (`Settings::person`).
#[derive(Debug, PartialEq, Eq)]
pub enum Person {
    /// The active account's, or nothing to compare.
    Same,
    /// This other account's on this computer.
    Known(String),
    /// Somebody's without an account here.
    Unknown,
}

pub const SETTINGS_UNREADABLE: &str = "Settings could not be read. Sign in again.";

impl Settings {
    pub fn load(path: &Path) -> Self {
        let mut s: Self = match std::fs::read(path) {
            Err(_) => Self::default(),
            Ok(b) => match serde_json::from_slice(&b) {
                Ok(s) => s,
                Err(_) => {
                    // Never overwrite the only record of the accounts' keychain entries: keep it aside (an older
                    // copy aside stays too).
                    let mut bad = path.with_extension("json.bad");
                    for n in 1.. {
                        if !bad.exists() {
                            break;
                        }
                        bad = path.with_extension(format!("json.bad{n}"));
                    }
                    if std::fs::rename(path, &bad).is_err() {
                        let _ = std::fs::copy(path, &bad);
                    }
                    Self {
                        unreadable: true,
                        ..Default::default()
                    }
                }
            },
        };
        // Installs from before the flag that finished setup are onboarded.
        s.onboarded |= s.setup_done;
        s
    }

    /// Sign out: the app needs a sign-in again; server, theme, device label and onboarding stay.
    pub fn signed_out(&mut self) {
        self.setup_done = false;
    }

    /// A session is connected: setup is done, also on a first run (easy-first-sign-in).
    pub fn signed_in(&mut self) {
        self.setup_done = true;
        self.onboarded = true;
    }

    pub fn active_account(&self) -> Option<(&String, &Account)> {
        let id = self.active.as_ref()?;
        self.accounts.get_key_value(id)
    }

    /// Whose a link with `code` (`deeplink::who_code`) to `server` is.
    pub fn person(&self, server: &str, code: &str) -> Person {
        let is = |a: &Account| {
            a.server == server
                && a.user_id
                    .as_deref()
                    .is_some_and(|u| crate::deeplink::who_code(server, u) == code)
        };
        match self.active_account() {
            Some((_, a)) if a.server == server && a.user_id.is_some() && !is(a) => self
                .accounts
                .iter()
                .find(|(_, a)| is(a))
                .map_or(Person::Unknown, |(id, _)| Person::Known(id.clone())),
            _ => Person::Same,
        }
    }

    /// Accounts by last use, newest first; the active one always first.
    pub fn ordered(&self) -> Vec<(&String, &Account)> {
        let active = self.active.as_deref();
        let mut v: Vec<_> = self.accounts.iter().collect();
        v.sort_by(|a, b| {
            (Some(b.0.as_str()) == active)
                .cmp(&(Some(a.0.as_str()) == active))
                .then(b.1.last_used_at.cmp(&a.1.last_used_at))
                .then(a.0.cmp(b.0))
        });
        v
    }

    /// Copy the active account's values into the mirror fields; before the one-time conversion the legacy values
    /// stay as they are (the conversion still needs them).
    fn mirror(&mut self) {
        if self.accounts_v == 0 {
            return;
        }
        if let Some(a) = self
            .active
            .as_ref()
            .and_then(|id| self.accounts.get(id))
            .cloned()
        {
            self.server = Some(a.server);
            self.issuer = a.issuer;
            self.client_id = a.client_id;
            self.last_event_id = a.last_event_id;
        }
    }

    fn mark_used(&mut self, server: &str) {
        if !self.used_servers.iter().any(|s| s == server) {
            self.used_servers.push(server.into());
        }
    }

    /// Make `id` the active account (after its session resumed or signed in).
    pub fn activate(&mut self, id: &str, now: i64) {
        if let Some(a) = self.accounts.get_mut(id) {
            a.last_used_at = now;
            a.ended = false;
            self.active = Some(id.into());
            self.mirror();
        }
    }

    /// A sign-in counted: store it on the matching account or a new one and make it active. `row` is the
    /// account the sign-in was started from (a row showing "Sign in"); a row whose person is unknown is filled.
    #[allow(clippy::too_many_arguments)]
    pub fn upsert_account(
        &mut self,
        server: &str,
        issuer: &str,
        client_id: &str,
        user_id: &str,
        name: &str,
        row: Option<&str>,
        now: i64,
        new_id: &mut dyn FnMut() -> String,
    ) -> Upsert {
        let same = |a: &Account| a.server == server && a.user_id.as_deref() == Some(user_id);
        // A row is filled only by its own person, or (person unknown) when it shows "Sign in": a live row of
        // someone else is never taken over.
        let row = row.filter(|r| {
            self.accounts.get(*r).is_some_and(|a| {
                a.server == server && (same(a) || (a.user_id.is_none() && a.ended))
            })
        });
        let existing = self
            .accounts
            .iter()
            .find(|(_, a)| same(a))
            .map(|(id, _)| id.clone());
        let (id, merged) = match (row, existing) {
            (Some(r), Some(e)) if r != e => (r.to_string(), Some(e)),
            (Some(r), _) => (r.to_string(), None),
            (None, Some(e)) => (e, None),
            (None, None) => (new_id(), None),
        };
        // A merged row's cursor is the same person's stream on the same server: keep the newer one.
        let merged_cursor = merged
            .as_ref()
            .and_then(|m| self.accounts.remove(m))
            .map(|a| a.last_event_id)
            .unwrap_or(0);
        let existed = self.accounts.contains_key(&id);
        let a = self.accounts.entry(id.clone()).or_default();
        a.server = server.into();
        a.user_id = Some(user_id.into());
        a.issuer = Some(issuer.into());
        a.client_id = Some(client_id.into());
        a.name = Some(name.into()).filter(|n: &String| !n.is_empty());
        a.ended = false;
        a.last_event_id = a.last_event_id.max(merged_cursor);
        self.typed = None;
        self.mark_used(server);
        self.activate(&id, now);
        Upsert {
            id,
            existed,
            merged,
        }
    }

    /// The server's checked config for an account (start or switch repair).
    pub fn remember_config(&mut self, id: &str, issuer: &str, client_id: &str) {
        if let Some(a) = self.accounts.get_mut(id) {
            a.issuer = Some(issuer.into());
            a.client_id = Some(client_id.into());
        }
        if self.active.as_deref() == Some(id) {
            self.mirror();
        }
    }

    /// `/api/app/me` answered for account `id` (a converted account learns who it is): fill its person, and merge
    /// another row of the same person on the same server into it. Returns the merged row (its session is to be
    /// revoked by the caller).
    pub fn learn_identity(
        &mut self,
        id: &str,
        user_id: &str,
        name: &str,
    ) -> Option<(String, Account)> {
        let server = self.accounts.get(id)?.server.clone();
        let other = self
            .accounts
            .iter()
            .find(|(k, a)| *k != id && a.server == server && a.user_id.as_deref() == Some(user_id))
            .map(|(k, _)| k.clone());
        let merged = other.and_then(|o| self.accounts.remove(&o).map(|a| (o, a)));
        let a = self.accounts.get_mut(id)?;
        if let Some((_, m)) = &merged {
            a.last_event_id = a.last_event_id.max(m.last_event_id);
        }
        a.user_id = Some(user_id.into());
        a.name = Some(name.into()).filter(|n: &String| !n.is_empty());
        merged
    }

    /// At start: rows whose keychain entry is gone show "Sign in" (design 5). True when something changed.
    pub fn mark_missing_ended(&mut self, store: &dyn SecretStore) -> bool {
        let mut changed = false;
        for (id, a) in self.accounts.iter_mut() {
            if !a.ended && matches!(store.get(&refresh_key(id)), Ok(None)) {
                a.ended = true;
                changed = true;
            }
        }
        changed
    }

    /// Its sign-in ended: the row shows "Sign in".
    pub fn mark_ended(&mut self, id: &str) {
        if let Some(a) = self.accounts.get_mut(id) {
            a.ended = true;
        }
    }

    /// Sign out or Remove account; the mirror keeps the server for the signed-out screen.
    pub fn remove_account(&mut self, id: &str) {
        self.accounts.remove(id);
        if self.active.as_deref() == Some(id) {
            self.active = None;
        }
    }

    /// An event of account `id` arrived: only that account's cursor moves.
    pub fn on_event(&mut self, id: &str, event_id: i64) {
        if let Some(a) = self.accounts.get_mut(id) {
            a.last_event_id = event_id;
            if self.accounts_v != 0 && self.active.as_deref() == Some(id) {
                self.last_event_id = event_id;
            }
        }
    }

    /// Record a pending revoke, save, then put the token in the keychain (design 5, crash-safe order). `None`
    /// when the keychain cannot hold it (Linux without a secret service): the caller retries from memory.
    #[allow(clippy::too_many_arguments)]
    pub fn queue_revoke(
        &mut self,
        store: &dyn SecretStore,
        server: &str,
        issuer: &str,
        client_id: &str,
        refresh: &str,
        now: i64,
        new_id: &mut dyn FnMut() -> String,
        save: &mut dyn FnMut(&Settings) -> bool,
    ) -> Option<String> {
        let r = new_id();
        self.pending_revokes.insert(
            r.clone(),
            PendingRevoke {
                server: server.into(),
                issuer: issuer.into(),
                client_id: client_id.into(),
                since: now,
            },
        );
        if !save(self) || store.set(&revoke_key(&r), refresh).is_err() {
            self.pending_revokes.remove(&r);
            save(self);
            return None;
        }
        Some(r)
    }

    /// At start: drop pending records whose token never reached the keychain, and those whose token is already an
    /// account's (a sign-in that stopped between moving its token and dropping its record: revoking it would sign
    /// the account out). True when something changed.
    pub fn drop_orphan_revokes(&mut self, store: &dyn SecretStore) -> bool {
        let before = self.pending_revokes.len();
        let live: Vec<String> = self
            .accounts
            .keys()
            .filter_map(|id| store.get(&refresh_key(id)).ok().flatten())
            .collect();
        self.pending_revokes
            .retain(|r, _| match store.get(&revoke_key(r)) {
                Ok(None) => false,
                Ok(Some(t)) if live.contains(&t) => {
                    let _ = store.delete(&revoke_key(r));
                    false
                }
                _ => true,
            });
        before != self.pending_revokes.len()
    }

    /// One-time conversion of an older version's single sign-in into an account, and the cleanup of a legacy
    /// keychain entry (the server origin) left over from it (design.md "Migration Plan"). Runs at every start;
    /// idempotent. `save` is called whenever the settings must be on disk before the keychain changes.
    pub fn migrate(
        &mut self,
        store: &dyn SecretStore,
        new_id: &mut dyn FnMut() -> String,
        save: &mut dyn FnMut(&Settings) -> bool,
    ) {
        if self.accounts_v == 0 {
            let Some(server) = self.server.clone() else {
                self.accounts_v = 1;
                save(self);
                return;
            };
            match store.get(&server) {
                Err(_) => return, // keychain locked: convert at the next start, legacy values stay
                Ok(None) => {
                    self.accounts_v = 1;
                    self.mirror();
                    save(self);
                    return;
                }
                Ok(Some(_)) => {
                    let id = new_id();
                    self.accounts.insert(
                        id.clone(),
                        Account {
                            server: server.clone(),
                            issuer: self.issuer.clone(),
                            client_id: self.client_id.clone(),
                            last_event_id: self.last_event_id,
                            ..Default::default()
                        },
                    );
                    // A sign-in made while the keychain was locked keeps its account active.
                    let was_active = self.active.clone();
                    self.active.get_or_insert(id.clone());
                    self.accounts_v = 1;
                    if !save(self) {
                        // Not on disk: the token must not move under an id that only exists in memory.
                        self.accounts.remove(&id);
                        self.active = was_active;
                        self.accounts_v = 0;
                        return;
                    }
                }
            }
        }
        // Legacy entries (keyed by server origin) still holding a token.
        let mut servers: Vec<String> = self.accounts.values().map(|a| a.server.clone()).collect();
        servers.extend(self.server.clone());
        servers.sort();
        servers.dedup();
        for server in servers {
            let Ok(Some(old)) = store.get(&server) else {
                continue;
            };
            let target = self
                .accounts
                .iter()
                .find(|(id, a)| {
                    a.server == server
                        && a.user_id.is_none()
                        && !a.ended
                        && matches!(store.get(&refresh_key(id)), Ok(None))
                })
                .map(|(id, _)| id.clone());
            if let Some(id) = target {
                // Move: new entry first; the legacy one is deleted only once the new one is written.
                if store.set(&refresh_key(&id), &old).is_ok() {
                    let _ = store.delete(&server);
                }
                continue;
            }
            let mut current = Vec::new();
            for id in self.accounts.keys() {
                match store.get(&refresh_key(id)) {
                    Ok(t) => current.extend(t),
                    Err(_) => return, // keychain unreadable now: decide at a later start
                }
            }
            let same = current.contains(&old);
            if !same {
                let (issuer, client_id) = self
                    .accounts
                    .values()
                    .find(|a| a.server == server)
                    .map(|a| (a.issuer.clone(), a.client_id.clone()))
                    .unwrap_or((self.issuer.clone(), self.client_id.clone()));
                let now = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_secs() as i64)
                    .unwrap_or(0);
                if self
                    .queue_revoke(
                        store,
                        &server,
                        issuer.as_deref().unwrap_or_default(),
                        client_id.as_deref().unwrap_or_default(),
                        &old,
                        now,
                        new_id,
                        save,
                    )
                    .is_none()
                {
                    continue;
                }
            }
            let _ = store.delete(&server);
        }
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
