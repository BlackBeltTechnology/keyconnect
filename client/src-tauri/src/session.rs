//! Connect, sign-in and sign-out flows (desktop-client "Server discovery before sign-in", "Own sign-in with
//! Keycloak PKCE", "Device label at sign-in", "Sign out while offline"). No Tauri types: the shell passes in
//! how to open the browser.

use crate::api::{Api, DeviceIn, PublicConfig};
use crate::loopback::{self, PortBusy};
use crate::oidc::{self, Oidc, OidcError};
use crate::tokens::{SecretStore, Tokens};
use crate::{app_version, config};
use std::sync::Arc;
use std::time::Duration;
use tokio::task::JoinHandle;

#[derive(Debug)]
pub enum ConnectError {
    /// 5xx, unreadable config, unreachable, or an issuer on another origin: "This server could not be used".
    Unusable,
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
    let cfg = Api::new(server, None)
        .public_config()
        .await
        .map_err(|_| ConnectError::Unusable)?;
    config::check_issuer(server, &cfg).map_err(|_| ConnectError::Unusable)?;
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

pub struct Connected {
    pub api: Arc<Api>,
    pub tokens: Arc<Tokens>,
    /// The session this sign-in replaced, when revoking it failed: retry with `retry_revoke`.
    pub replaced: Option<String>,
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

/// App start (desktop-keep-login): read the stored session, then the server's config once. A remembered
/// issuer is used only if it passes the sign-in checks; the readable config's values win and are returned in
/// `remember` when they differ. Below `minAppVersion` the client is latched to must-update (no `/api/app/*`).
/// With the server unreachable the session resumes on valid remembered values, else asks for sign-in.
pub async fn resume(
    server: &str,
    remembered: Option<(String, String)>,
    store: Arc<dyn SecretStore>,
) -> ResumeOutcome {
    let refresh = match store.get(server) {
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
            (Err(ConnectError::Unusable), Some((i, c))) => (i, c, false, vec![], None),
            (Err(ConnectError::Unusable), None) => {
                return ResumeOutcome::NeedsSignIn {
                    keychain_unreadable: false,
                }
            }
        };
    let oidc = Oidc::new(&issuer, &client_id);
    let tokens = Arc::new(Tokens::with_refresh(oidc, store, server, Some(refresh)));
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    if must_update {
        api.set_must_update();
    }
    ResumeOutcome::Resumed(Box::new(Resumed {
        conn: Connected {
            api,
            tokens,
            replaced: None,
        },
        must_update,
        features,
        remember,
    }))
}

/// Authorization code + PKCE in the system browser, redirect to `http://127.0.0.1:<port>/callback`.
/// Drop the future to cancel (the listener closes).
pub async fn sign_in(
    server: &str,
    cfg: &PublicConfig,
    store: Arc<dyn SecretStore>,
    device_label: &str,
    fresh: bool,
    open_browser: impl FnOnce(String) -> Result<(), String>,
) -> Result<Connected, SignInError> {
    let oidc = Oidc::new(&cfg.issuer, &cfg.desktop_client_id);
    let old = store.get(server).ok().flatten();
    let pkce = oidc::pkce();
    let state = oidc::random_token();
    let lb = loopback::bind(0)
        .await
        .map_err(SignInError::Port)?
        .late_404();
    let redirect_uri = format!("http://127.0.0.1:{}/callback", lb.port());
    open_browser(oidc.authorize_url(&redirect_uri, &state, &pkce.challenge, fresh))
        .map_err(SignInError::Browser)?;
    let redirect = lb.wait("/callback".into(), state).await;
    let code = url::Url::parse(&redirect)
        .ok()
        .and_then(|u| {
            u.query_pairs()
                .find(|(k, _)| k == "code")
                .map(|(_, v)| v.into_owned())
        })
        .ok_or(SignInError::Refused)?;
    let t = oidc
        .exchange(&code, &redirect_uri, &pkce.verifier)
        .await
        .map_err(|e| match e {
            OidcError::Refused => SignInError::Refused,
            OidcError::Network(e) => SignInError::Network(e),
        })?;
    let new_refresh = t.refresh_token.clone();
    let tokens = Arc::new(Tokens::new(oidc.clone(), store, server));
    tokens.signed_in(t).await;
    // The replaced offline session is revoked (Keycloak revokes per session), so repeated sign-ins leave none.
    let mut replaced = None;
    if let Some(old) = old.filter(|o| Some(o) != new_refresh.as_ref()) {
        if oidc.revoke(&old).await.is_err() {
            replaced = Some(old);
        }
    }
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    // The server shows the label in the web client's devices list. Best effort: sign-in stands without it.
    let _ = api
        .register_device(&DeviceIn {
            label: device_label.into(),
            app_version: app_version().into(),
        })
        .await;
    Ok(Connected {
        api,
        tokens,
        replaced,
    })
}

/// Revoke `refresh` every `every` until the server accepts it ("Sign out while offline").
pub fn retry_revoke(
    oidc: Oidc,
    refresh: String,
    every: Duration,
) -> JoinHandle<Result<(), OidcError>> {
    tokio::spawn(async move {
        loop {
            tokio::time::sleep(every).await;
            if oidc.revoke(&refresh).await.is_ok() {
                return Ok(());
            }
        }
    })
}

/// Forget tokens locally at once; revoke the offline session now, or keep retrying in the background while
/// the server is unreachable (the token is then held in memory only). Returns the retry task, if any.
pub async fn sign_out(
    api: Arc<Api>,
    retry_every: Duration,
) -> Option<JoinHandle<Result<(), OidcError>>> {
    let tokens = api.tokens()?.clone();
    let _ = tokio::time::timeout(Duration::from_secs(5), api.signout()).await;
    let refresh = tokens.forget().await?;
    let oidc = tokens.oidc().clone();
    match oidc.revoke(&refresh).await {
        Ok(()) => None,
        Err(_) => Some(retry_revoke(oidc, refresh, retry_every)),
    }
}
