//! Connect, sign-in and sign-out flows (desktop-client "Server discovery before sign-in", "Own sign-in with
//! Keycloak PKCE", "Device label at sign-in", "Sign out while offline"). No Tauri types: the shell passes in
//! how to open the browser.

use crate::api::{Api, ApiError, AppMe, DeviceIn, PublicConfig};
use crate::config::Why;
use crate::login::PAGE_WAIT;
use crate::loopback::{self, Page, PortBusy};
use crate::oidc::{self, Oidc, OidcError};
use crate::settings::PendingRevoke;
use crate::tokens::{SecretStore, Tokens};
use crate::{app_version, config};
use std::sync::Arc;

#[derive(Debug)]
pub enum ConnectError {
    /// 5xx, unreadable config, unreachable, or an issuer on another origin.
    Unusable(Why),
    /// Different API major: "Your server and app versions don't match".
    Mismatch,
}

pub struct Discovered {
    pub config: PublicConfig,
    /// This app is below `minAppVersion`: show must-update and make no `/api/app/*` call.
    pub must_update: bool,
}

/// Read `/api/public/config` without a token and check it.
pub async fn discover(server: &str) -> Result<Discovered, ConnectError> {
    let cfg = Api::new(server, None).public_config().await.map_err(|e| {
        ConnectError::Unusable(match e {
            ApiError::Network(e) => Why::of_network(&e),
            ApiError::Http { status, .. } if status >= 500 => Why::Error(status),
            _ => Why::NotKeyConnect,
        })
    })?;
    config::check_issuer(server, &cfg).map_err(|_| ConnectError::Unusable(Why::OtherAddress))?;
    if config::compat(config::APP_API_VERSION, &cfg.api_version) == config::Compat::Mismatch {
        return Err(ConnectError::Mismatch);
    }
    let must_update = config::below_min(app_version(), &cfg.min_app_version);
    Ok(Discovered {
        config: cfg,
        must_update,
    })
}

#[derive(Debug)]
pub enum SignInError {
    Browser(String),
    Port(PortBusy),
    Refused,
    Network(String),
}

/// What the app and the browser's page say when a sign-in did not finish.
pub const SIGN_IN_FAILED: &str = "Sign-in did not finish: the server did not answer. Try again.";
pub const SIGN_IN_REFUSED: &str = "Sign-in was refused";
pub const MUST_UPDATE: &str = "KeyConnect must be updated";

/// The browser's page: "You're signed in" only once the app is (easy-first-sign-in D10).
fn outcome_page(r: &Result<SignedIn, SignInError>) -> Page<'_> {
    let message = match r {
        Ok(s) => match &s.me {
            Ok(_) => return Page::SignedIn,
            Err(ApiError::MustUpdate) => MUST_UPDATE,
            Err(_) => SIGN_IN_FAILED,
        },
        Err(SignInError::Refused) => SIGN_IN_REFUSED,
        Err(_) => SIGN_IN_FAILED,
    };
    Page::NotSignedIn { message }
}

pub struct Connected {
    pub api: Arc<Api>,
    pub tokens: Arc<Tokens>,
}

/// A completed browser sign-in. It counts only when `me` answered (desktop-client "A new sign-in replaces the
/// stored session"); its token sits under the key the caller passed until the caller moves it (`Tokens::rekey`).
pub struct SignedIn {
    pub conn: Connected,
    pub me: Result<AppMe, ApiError>,
}

pub struct Resumed {
    pub conn: Connected,
    pub must_update: bool,
    pub features: Vec<String>,
    /// The server's checked config when its issuer or client id differ from the remembered ones: remember it.
    pub remember: Option<PublicConfig>,
}

pub enum ResumeOutcome {
    Resumed(Box<Resumed>),
    /// Show the sign-in step for the same server; a stored token is kept.
    NeedsSignIn {
        keychain_unreadable: bool,
    },
    /// Different API major: "Your server and app versions don't match"; the stored token is kept.
    Mismatch,
}

/// App start or switch (desktop-keep-login, desktop-remember-servers): read the session stored under `key` (the
/// account's `refresh@<id>`), then the server's config once. A remembered
/// issuer is used only if it passes the sign-in checks; the readable config's values win and are returned in
/// `remember` when they differ. Below `minAppVersion` the client is latched to must-update (no `/api/app/*`).
/// With the server unreachable the session resumes on valid remembered values, else asks for sign-in.
pub async fn resume(
    server: &str,
    key: &str,
    remembered: Option<(String, String)>,
    store: Arc<dyn SecretStore>,
) -> ResumeOutcome {
    let refresh = match store.get(key) {
        Ok(Some(r)) => r,
        Ok(None) => {
            return ResumeOutcome::NeedsSignIn {
                keychain_unreadable: false,
            }
        }
        Err(_) => {
            return ResumeOutcome::NeedsSignIn {
                keychain_unreadable: true,
            }
        }
    };
    let remembered = remembered.filter(|(i, _)| config::check_issuer_str(server, i).is_ok());
    let (issuer, client_id, must_update, features, remember) =
        match (discover(server).await, remembered) {
            (Err(ConnectError::Mismatch), _) => return ResumeOutcome::Mismatch,
            (Ok(d), r) => {
                let pair = (d.config.issuer.clone(), d.config.desktop_client_id.clone());
                let remember = (r.as_ref() != Some(&pair)).then(|| d.config.clone());
                (pair.0, pair.1, d.must_update, d.config.features, remember)
            }
            (Err(ConnectError::Unusable(_)), Some((i, c))) => (i, c, false, vec![], None),
            (Err(ConnectError::Unusable(_)), None) => {
                return ResumeOutcome::NeedsSignIn {
                    keychain_unreadable: false,
                }
            }
        };
    let oidc = Oidc::new(&issuer, &client_id);
    let tokens = Arc::new(Tokens::with_refresh(oidc, store, key, Some(refresh)));
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    if must_update {
        api.set_must_update();
    }
    ResumeOutcome::Resumed(Box::new(Resumed {
        conn: Connected { api, tokens },
        must_update,
        features,
        remember,
    }))
}

/// Authorization code + PKCE in the system browser, redirect to `http://127.0.0.1:<port>/callback`.
/// Drop the future to cancel (the listener closes). The new refresh token is stored under `key` right after the
/// code exchange: the caller passes a pending-revoke key (`revoke@<r>`, recorded before), so a cancel, quit or
/// crash before the sign-in counts still revokes it.
pub async fn sign_in(
    server: &str,
    cfg: &PublicConfig,
    store: Arc<dyn SecretStore>,
    key: &str,
    device_label: &str,
    fresh: bool,
    open_browser: impl FnOnce(String) -> Result<(), String>,
) -> Result<SignedIn, SignInError> {
    let oidc = Oidc::new(&cfg.issuer, &cfg.desktop_client_id);
    let pkce = oidc::pkce();
    let state = oidc::random_token();
    let lb = loopback::bind(0)
        .await
        .map_err(SignInError::Port)?
        .late_404();
    let redirect_uri = format!("http://127.0.0.1:{}/callback", lb.port());
    open_browser(oidc.authorize_url(&redirect_uri, &state, &pkce.challenge, fresh))
        .map_err(SignInError::Browser)?;
    let (redirect, held) = lb.wait_held("/callback".into(), state).await;
    let finish = finish_sign_in(
        server,
        oidc,
        store,
        key,
        device_label,
        &redirect,
        &redirect_uri,
        &pkce.verifier,
    );
    held.answer_after(PAGE_WAIT, finish, outcome_page).await
}

/// The browser came back: exchange the code, register the device, ask who signed in.
#[allow(clippy::too_many_arguments)]
async fn finish_sign_in(
    server: &str,
    oidc: Oidc,
    store: Arc<dyn SecretStore>,
    key: &str,
    device_label: &str,
    redirect: &str,
    redirect_uri: &str,
    verifier: &str,
) -> Result<SignedIn, SignInError> {
    let code = url::Url::parse(redirect)
        .ok()
        .and_then(|u| {
            u.query_pairs()
                .find(|(k, _)| k == "code")
                .map(|(_, v)| v.into_owned())
        })
        .ok_or(SignInError::Refused)?;
    let t = oidc
        .exchange(&code, redirect_uri, verifier)
        .await
        .map_err(|e| match e {
            OidcError::Refused => SignInError::Refused,
            OidcError::Network(e) => SignInError::Network(e),
        })?;
    let tokens = Arc::new(Tokens::with_refresh(oidc, store, key, None));
    tokens.signed_in(t).await;
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    // The server shows the label in the web client's devices list. Best effort: sign-in stands without it.
    let _ = api
        .register_device(&DeviceIn {
            label: device_label.into(),
            app_version: app_version().into(),
        })
        .await;
    let me = api.me().await;
    Ok(SignedIn {
        conn: Connected { api, tokens },
        me,
    })
}

/// One try of a pending revoke (desktop-client "Sign out while offline", design.md decision 5). The issuer is
/// checked like a remembered one first (a failing one is replaced by the server's checked config). With the token under `key`: refresh once (the rotated token is written back
/// to `key` before use), `POST /api/app/signout` (ends the device row and the offline session), else the Keycloak
/// revoke. True when done: revoked, or the session is already gone; the entry under `key` is deleted then.
pub async fn revoke_pending(p: &PendingRevoke, store: Arc<dyn SecretStore>, key: &str) -> bool {
    let refresh = match store.get(key) {
        Ok(Some(r)) => r,
        Ok(None) => return true,
        Err(_) => return false, // keychain unreadable now: try again later
    };
    // Like a remembered issuer: one that fails the checks is replaced by the server's checked config.
    let (issuer, client_id) = if config::check_issuer_str(&p.server, &p.issuer).is_ok() {
        (p.issuer.clone(), p.client_id.clone())
    } else {
        match discover(&p.server).await {
            Ok(d) => (d.config.issuer, d.config.desktop_client_id),
            Err(_) => return false,
        }
    };
    let tokens = Arc::new(Tokens::with_refresh(
        Oidc::new(&issuer, &client_id),
        store.clone(),
        key,
        Some(refresh),
    ));
    let api = Api::new(&p.server, Some(tokens.clone()));
    // No outer timeout: dropping the call mid-refresh could lose a rotated token (the HTTP client has its own).
    match api.signout().await {
        Ok(()) => {
            tokens.forget().await;
            return true;
        }
        // The refresh itself was refused: the session is gone already.
        Err(ApiError::SignedOut) if !tokens.has_session().await => return true,
        // Any other answer (a 401 of the server, 5xx, offline): revoke at Keycloak directly.
        Err(_) => {}
    }
    let Some(refresh) = tokens.refresh_token().await else {
        return true;
    };
    if tokens.oidc().revoke(&refresh).await.is_ok() {
        tokens.forget().await;
        return true;
    }
    false
}

/// A pending revoke older than this is given up: its keychain entry is deleted unrevoked.
pub const REVOKE_GIVE_UP: i64 = 30 * 24 * 3600;

/// One pass over the pending revokes (at start and every minute), except `skip` (the in-flight sign-in's own). Returns
/// the ids that are done: revoked, already gone, never stored (a sign-in that failed before the keychain write, issue
/// #3) or past `REVOKE_GIVE_UP` (entry deleted). The caller removes them from the settings.
pub async fn revoke_pass(
    pending: &std::collections::BTreeMap<String, PendingRevoke>,
    skip: &std::collections::HashSet<String>,
    store: Arc<dyn SecretStore>,
    now: i64,
) -> Vec<String> {
    let mut done = Vec::new();
    for (r, p) in pending {
        if skip.contains(r) {
            continue;
        }
        let key = crate::settings::revoke_key(r);
        let ok = if now - p.since > REVOKE_GIVE_UP {
            let _ = store.delete(&key);
            true
        } else {
            revoke_pending(p, store.clone(), &key).await
        };
        if ok {
            done.push(r.clone());
        }
    }
    done
}
