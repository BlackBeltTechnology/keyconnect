//! Token storage and single-flight refresh (desktop-client "Token storage", "Own sign-in with Keycloak PKCE").
//! The refresh token lives in the OS keychain and in no file; without a keychain it stays in memory only.

use crate::api::ApiError;
use crate::oidc::{Oidc, OidcError, TokenResponse};
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use tokio::time::{Duration, Instant};

pub const NOT_REMEMBERED: &str =
    "Sign-in cannot be remembered on this computer. You will sign in at each start.";
pub const KEYCHAIN_UNREADABLE: &str = "Sign-in could not be read from the keychain. Sign in again.";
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

/// OS keychain (macOS Keychain, Windows Credential Manager, Secret Service on Linux).
pub struct Keychain;

impl SecretStore for Keychain {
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
    refresh: Option<String>,
}

pub struct Tokens {
    oidc: Oidc,
    store: Arc<dyn SecretStore>,
    key: String,
    state: tokio::sync::Mutex<State>,
    remembered: AtomicBool,
}

impl Tokens {
    /// `key` names the keychain entry (the server origin). A stored refresh token is picked up.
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
            key: key.into(),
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

    fn keep(&self, refresh: &str) {
        let ok = self.store.set(&self.key, refresh).is_ok();
        self.remembered.store(ok, Ordering::SeqCst);
    }

    pub async fn signed_in(&self, t: TokenResponse) {
        let mut s = self.state.lock().await;
        s.access = Some(t.access_token);
        s.expires_at = Some(Instant::now() + Duration::from_secs(t.expires_in.max(0) as u64));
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
        if let (Some(a), Some(exp)) = (&s.access, s.expires_at) {
            if Instant::now() + SKEW < exp {
                return Ok(a.clone());
            }
        }
        let refresh = s.refresh.clone().ok_or(ApiError::SignedOut)?;
        match self.oidc.refresh(&refresh).await {
            Ok(t) => {
                let access = t.access_token.clone();
                s.access = Some(t.access_token);
                s.expires_at =
                    Some(Instant::now() + Duration::from_secs(t.expires_in.max(0) as u64));
                if let Some(r) = t.refresh_token {
                    self.keep(&r);
                    s.refresh = Some(r);
                }
                Ok(access)
            }
            Err(OidcError::Refused) => {
                *s = State::default();
                let _ = self.store.delete(&self.key);
                Err(ApiError::SignedOut)
            }
            Err(OidcError::Network(e)) => Err(ApiError::Network(e)),
        }
    }

    /// Forget every token locally (keychain entry too) and return the refresh token for the server revoke.
    pub async fn forget(&self) -> Option<String> {
        let mut s = self.state.lock().await;
        let _ = self.store.delete(&self.key);
        std::mem::take(&mut *s).refresh
    }
}
