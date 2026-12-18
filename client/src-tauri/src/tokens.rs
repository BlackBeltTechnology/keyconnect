//! Token storage and single-flight refresh (desktop-client "Token storage", "Own sign-in with Keycloak PKCE").
//! The refresh token lives in the OS keychain and in no file; without a keychain it stays in memory only.

use crate::api::ApiError;
use crate::oidc::{Oidc, OidcError, TokenResponse};
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::SystemTime;
use tokio::time::{Duration, Instant};

pub const NOT_REMEMBERED: &str =
    "Sign-in cannot be remembered on this computer. You will sign in at each start.";
/// Shown while the stored session cannot be read; the app keeps trying (never-sign-users-out D6).
pub const KEYCHAIN_UNREADABLE: &str =
    "Sign-in could not be read from the keychain yet. KeyConnect keeps trying; unlock the keychain or sign in.";
const KEYCHAIN_SERVICE: &str = "com.keyconnect.desktop";
/// Refresh this long before the access token expires.
const SKEW: Duration = Duration::from_secs(20);

#[derive(Debug)]
pub struct StoreError(pub String);

pub trait SecretStore: Send + Sync {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError>;
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError>;
    fn delete(&self, key: &str) -> Result<(), StoreError>;
}

/// Runs each call of `S` on its own short-lived thread, which is outside any tokio runtime. The Secret Service
/// backend (zbus) blocks on its own runtime and panics when called from a tokio thread (issue #3). A panic in `S`
/// becomes a `StoreError`, so callers fall back to memory-only instead of dying. A call that does not return within
/// the timeout (an ignored unlock prompt, a stalled D-Bus) also becomes a `StoreError`; its thread is left to finish
/// on its own, so it never blocks the app or the next keychain call.
pub struct OffRuntime<S> {
    store: std::sync::Arc<S>,
    timeout: std::time::Duration,
}

/// Long enough for a gnome-keyring unlock prompt the user answers; a sign-in never waits longer.
pub const KEYCHAIN_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(60);

impl<S: SecretStore + 'static> OffRuntime<S> {
    pub fn new(store: S) -> Self {
        Self::with_timeout(store, KEYCHAIN_TIMEOUT)
    }
    pub fn with_timeout(store: S, timeout: std::time::Duration) -> Self {
        Self {
            store: std::sync::Arc::new(store),
            timeout,
        }
    }
    fn run<T: Send + 'static>(
        &self,
        f: impl FnOnce(&S) -> Result<T, StoreError> + Send + 'static,
    ) -> Result<T, StoreError> {
        let (tx, rx) = std::sync::mpsc::channel();
        let store = self.store.clone();
        std::thread::spawn(move || {
            let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| f(&store)))
                .unwrap_or_else(|_| Err(StoreError("the keychain call panicked".into())));
            let _ = tx.send(r);
        });
        rx.recv_timeout(self.timeout)
            .unwrap_or_else(|_| Err(StoreError("the keychain did not answer".into())))
    }
}

impl<S: SecretStore + 'static> SecretStore for OffRuntime<S> {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError> {
        let key = key.to_owned();
        self.run(move |s| s.get(&key))
    }
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError> {
        let (key, value) = (key.to_owned(), value.to_owned());
        self.run(move |s| s.set(&key, &value))
    }
    fn delete(&self, key: &str) -> Result<(), StoreError> {
        let key = key.to_owned();
        self.run(move |s| s.delete(&key))
    }
}

/// OS keychain (macOS Keychain, Windows Credential Manager, Secret Service on Linux). Only Linux goes through
/// `OffRuntime` (zbus); macOS and Windows call their native APIs directly, as before.
pub struct Keychain;

#[cfg(target_os = "linux")]
impl SecretStore for Keychain {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError> {
        OffRuntime::new(RawKeychain).get(key)
    }
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError> {
        OffRuntime::new(RawKeychain).set(key, value)
    }
    fn delete(&self, key: &str) -> Result<(), StoreError> {
        OffRuntime::new(RawKeychain).delete(key)
    }
}

#[cfg(not(target_os = "linux"))]
impl SecretStore for Keychain {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError> {
        RawKeychain.get(key)
    }
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError> {
        RawKeychain.set(key, value)
    }
    fn delete(&self, key: &str) -> Result<(), StoreError> {
        RawKeychain.delete(key)
    }
}

struct RawKeychain;

impl SecretStore for RawKeychain {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError> {
        let e =
            keyring::Entry::new(KEYCHAIN_SERVICE, key).map_err(|e| StoreError(e.to_string()))?;
        match e.get_password() {
            Ok(v) => Ok(Some(v)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(StoreError(e.to_string())),
        }
    }
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError> {
        let e =
            keyring::Entry::new(KEYCHAIN_SERVICE, key).map_err(|e| StoreError(e.to_string()))?;
        e.set_password(value).map_err(|e| StoreError(e.to_string()))
    }
    fn delete(&self, key: &str) -> Result<(), StoreError> {
        let e =
            keyring::Entry::new(KEYCHAIN_SERVICE, key).map_err(|e| StoreError(e.to_string()))?;
        match e.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(StoreError(e.to_string())),
        }
    }
}

/// In-memory store (tests; also the stand-in for a missing keychain).
#[derive(Default)]
pub struct MemoryStore(Mutex<HashMap<String, String>>);

impl SecretStore for MemoryStore {
    fn get(&self, key: &str) -> Result<Option<String>, StoreError> {
        Ok(self.0.lock().unwrap().get(key).cloned())
    }
    fn set(&self, key: &str, value: &str) -> Result<(), StoreError> {
        self.0.lock().unwrap().insert(key.into(), value.into());
        Ok(())
    }
    fn delete(&self, key: &str) -> Result<(), StoreError> {
        self.0.lock().unwrap().remove(key);
        Ok(())
    }
}

#[derive(Default)]
struct State {
    access: Option<String>,
    expires_at: Option<Instant>,
    /// Same deadline on the wall clock: the monotonic clock stops while the computer sleeps (macOS, Linux).
    expires_wall: Option<SystemTime>,
    refresh: Option<String>,
}

impl State {
    fn set_access(&mut self, t: &TokenResponse) {
        let life = Duration::from_secs(t.expires_in.max(0) as u64);
        self.access = Some(t.access_token.clone());
        self.expires_at = Some(Instant::now() + life);
        self.expires_wall = Some(SystemTime::now() + life);
    }

    /// The cached access token while both clocks give it more than `SKEW`.
    fn valid(&self) -> Option<String> {
        match (&self.access, self.expires_at, self.expires_wall) {
            (Some(a), Some(m), Some(w))
                if access_fresh(m, w, Instant::now(), SystemTime::now()) =>
            {
                Some(a.clone())
            }
            _ => None,
        }
    }
}

/// An access token is used only while the monotonic AND the wall-clock deadline are more than `SKEW` ahead: after a
/// sleep the monotonic clock still says "valid" while the server (real time) already refuses the token
/// (never-sign-users-out D3).
pub fn access_fresh(
    mono_exp: Instant,
    wall_exp: SystemTime,
    mono_now: Instant,
    wall_now: SystemTime,
) -> bool {
    mono_now + SKEW < mono_exp && wall_now + SKEW < wall_exp
}

pub struct Tokens {
    oidc: Oidc,
    store: Arc<dyn SecretStore>,
    /// Keychain entry: `refresh@<account id>`, or `revoke@<id>` while a new sign-in is not yet an account.
    key: Mutex<String>,
    state: tokio::sync::Mutex<State>,
    remembered: AtomicBool,
}

impl Tokens {
    /// `key` names the keychain entry. A stored refresh token is picked up.
    pub fn new(oidc: Oidc, store: Arc<dyn SecretStore>, key: &str) -> Self {
        let refresh = store.get(key).ok().flatten();
        Self::with_refresh(oidc, store, key, refresh)
    }

    /// Like `new` with the refresh token already read from `store` (resume reads it once, before discovery).
    pub fn with_refresh(
        oidc: Oidc,
        store: Arc<dyn SecretStore>,
        key: &str,
        refresh: Option<String>,
    ) -> Self {
        let remembered = AtomicBool::new(true);
        Tokens {
            oidc,
            store,
            key: Mutex::new(key.into()),
            state: tokio::sync::Mutex::new(State {
                refresh,
                ..Default::default()
            }),
            remembered,
        }
    }

    pub fn oidc(&self) -> &Oidc {
        &self.oidc
    }

    /// False after a keychain write failed: the token is kept in memory only (show `NOT_REMEMBERED`).
    pub fn remembered(&self) -> bool {
        self.remembered.load(Ordering::SeqCst)
    }

    pub fn key(&self) -> String {
        self.key.lock().unwrap().clone()
    }

    fn keep(&self, refresh: &str) {
        let ok = self.store.set(&self.key(), refresh).is_ok();
        self.remembered.store(ok, Ordering::SeqCst);
    }

    pub async fn signed_in(&self, t: TokenResponse) {
        let mut s = self.state.lock().await;
        s.set_access(&t);
        if let Some(r) = t.refresh_token {
            self.keep(&r);
            s.refresh = Some(r);
        }
    }

    pub async fn has_session(&self) -> bool {
        self.state.lock().await.refresh.is_some()
    }

    /// Valid access token; refreshes at most once for any number of concurrent callers (the lock is held
    /// across the refresh, so waiters see the new token).
    pub async fn access_token(&self) -> Result<String, ApiError> {
        let mut s = self.state.lock().await;
        if let Some(a) = s.valid() {
            return Ok(a);
        }
        self.refresh_locked(&mut s).await
    }

    /// The server answered 401 to `rejected`: refresh, unless another caller already replaced that token (so a burst
    /// of 401s costs one refresh). Keycloak decides: `SignedOut` only on `invalid_grant` (never-sign-users-out D2).
    pub async fn renew(&self, rejected: &str) -> Result<String, ApiError> {
        let mut s = self.state.lock().await;
        if let Some(a) = s.valid().filter(|a| a != rejected) {
            return Ok(a);
        }
        s.access = None;
        self.refresh_locked(&mut s).await
    }

    /// Keep-alive: refresh now, even with a valid access token, so Keycloak's offline idle timer restarts.
    pub async fn refresh_now(&self) -> Result<(), ApiError> {
        let mut s = self.state.lock().await;
        self.refresh_locked(&mut s).await.map(|_| ())
    }

    async fn refresh_locked(&self, s: &mut State) -> Result<String, ApiError> {
        let refresh = s.refresh.clone().ok_or(ApiError::SignedOut)?;
        match self.oidc.refresh(&refresh).await {
            Ok(t) => {
                s.set_access(&t);
                if let Some(r) = t.refresh_token {
                    // A failed write leaves the newest token in memory only; the next rotation writes again.
                    self.keep(&r);
                    s.refresh = Some(r);
                }
                Ok(t.access_token)
            }
            Err(OidcError::Refused) => {
                *s = State::default();
                let _ = self.store.delete(&self.key());
                Err(ApiError::SignedOut)
            }
            Err(OidcError::Network(e)) => Err(ApiError::Network(e)),
        }
    }

    /// Forget every token locally (keychain entry too) and return the refresh token for the server revoke.
    pub async fn forget(&self) -> Option<String> {
        let mut s = self.state.lock().await;
        let _ = self.store.delete(&self.key());
        std::mem::take(&mut *s).refresh
    }

    /// Stop this instance for good and hand out its refresh token, keeping the keychain entry: the caller queues the
    /// revoke before it deletes the entry (desktop-remember-servers design 5). Later calls on it get `SignedOut`, so
    /// no in-flight request can rotate the token afterwards.
    pub async fn detach(&self) -> Option<String> {
        std::mem::take(&mut *self.state.lock().await).refresh
    }

    /// The current refresh token, without forgetting it.
    pub async fn refresh_token(&self) -> Option<String> {
        self.state.lock().await.refresh.clone()
    }

    /// Move the stored token to `key` (a new sign-in becomes an account): the new entry is written first, the old
    /// one deleted after, under the state lock so no refresh writes the old entry meanwhile.
    pub async fn rekey(&self, key: &str) -> bool {
        let s = self.state.lock().await;
        let old = self.key();
        let mut ok = true;
        if let Some(r) = &s.refresh {
            // A failed write leaves the session in memory only, like a missing keychain (`remembered` false).
            ok = self.store.set(key, r).is_ok();
            self.remembered.store(ok, Ordering::SeqCst);
        }
        *self.key.lock().unwrap() = key.into();
        let _ = self.store.delete(&old);
        ok
    }
}
