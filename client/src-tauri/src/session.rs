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
}

pub struct Resumed {
    pub conn: Connected,
    pub must_update: bool,
    pub features: Vec<String>,
}

/// App start with a stored session: re-read the server's config, and below `minAppVersion` latch the client to
/// must-update so it makes no `/api/app/*` call. `None` without a stored session.
pub async fn resume(
    server: &str,
    issuer: &str,
    client_id: &str,
    store: Arc<dyn SecretStore>,
) -> Option<Resumed> {
    let tokens = Arc::new(Tokens::new(Oidc::new(issuer, client_id), store, server));
    if !tokens.has_session().await {
        return None;
    }
    let (must_update, features) = match discover(server).await {
        Ok(d) => (d.must_update, d.config.features),
        Err(_) => (false, vec![]),
    };
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    if must_update {
        api.set_must_update();
    }
    Some(Resumed {
        conn: Connected { api, tokens },
        must_update,
        features,
    })
}

/// Authorization code + PKCE in the system browser, redirect to `http://127.0.0.1:<port>/callback`.
/// Drop the future to cancel (the listener closes).
pub async fn sign_in(
    server: &str,
    cfg: &PublicConfig,
    store: Arc<dyn SecretStore>,
    device_label: &str,
    open_browser: impl FnOnce(String) -> Result<(), String>,
) -> Result<Connected, SignInError> {
    let oidc = Oidc::new(&cfg.issuer, &cfg.desktop_client_id);
    let pkce = oidc::pkce();
    let state = oidc::random_token();
    let lb = loopback::bind(0)
        .await
        .map_err(SignInError::Port)?
        .late_404();
    let redirect_uri = format!("http://127.0.0.1:{}/callback", lb.port());
    open_browser(oidc.authorize_url(&redirect_uri, &state, &pkce.challenge))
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
    let tokens = Arc::new(Tokens::new(oidc, store, server));
    tokens.signed_in(t).await;
    let api = Arc::new(Api::new(server, Some(tokens.clone())));
    // The server shows the label in the web client's devices list. Best effort: sign-in stands without it.
    let _ = api
        .register_device(&DeviceIn {
            label: device_label.into(),
            app_version: app_version().into(),
        })
        .await;
    Ok(Connected { api, tokens })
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
        Err(_) => Some(tokio::spawn(async move {
            loop {
                tokio::time::sleep(retry_every).await;
                if oidc.revoke(&refresh).await.is_ok() {
                    return Ok(());
                }
            }
        })),
    }
}
