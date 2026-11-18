//! Provider login from the app (desktop-client "Connect a subscription", "Checks on server-provided login data",
//! "Loopback port in use").

use crate::api::{Api, ApiError, LoginRedirect, LoginStarted};
use crate::loopback::{self, PortBusy};
use serde_json::{json, Value};
use std::time::Duration;
use url::Url;

pub const COULD_NOT_START: &str = "Sign-in could not start";

#[derive(Debug, PartialEq, Eq)]
pub struct NotHttps;

/// Only an https authorize URL with a host opens a browser.
pub fn check_authorize_url(raw: &str) -> Result<Url, NotHttps> {
    let url = Url::parse(raw).map_err(|_| NotHttps)?;
    if url.scheme() != "https"
        || url.host_str().is_none_or(str::is_empty)
        || !url.username().is_empty()
    {
        return Err(NotHttps);
    }
    Ok(url)
}

#[derive(Debug)]
pub enum ProviderLoginError {
    Api(ApiError),
    CouldNotStart,
    PortBusy(PortBusy),
    TimedOut,
}

/// Error state for a busy loopback port (desktop-client "Loopback port in use"): the message, and whether the view
/// offers "Use a code instead" (the provider's `device_code_fallback`).
pub fn port_busy_state(busy: &PortBusy, device_code_fallback: bool) -> Value {
    json!({"message": busy.to_string(), "port_busy": true, "device_code": device_code_fallback})
}

/// How long the loopback listener waits for the provider redirect.
pub const REDIRECT_WAIT: Duration = Duration::from_secs(600);

/// Connect a provider account (desktop-client "Connect a subscription"): the server runs the OAuth flow; the app
/// only opens the authorize URL, catches the redirect on the provider's loopback port and posts the full redirect
/// URL back. Device code logins return `LoginStarted` for the view to show the code.
pub async fn provider_login(
    api: &Api,
    body: Value,
    open_browser: impl FnOnce(&str) -> Result<(), String>,
) -> Result<Value, ProviderLoginError> {
    let started: LoginStarted = serde_json::from_value(
        api.proxy("POST", "/api/app/logins", Some(body))
            .await
            .map_err(ProviderLoginError::Api)?,
    )
    .map_err(|e| ProviderLoginError::Api(ApiError::Decode(e.to_string())))?;
    if started.kind != "browser" {
        return serde_json::to_value(&started)
            .map_err(|e| ProviderLoginError::Api(ApiError::Decode(e.to_string())));
    }
    let url = started.authorize_url.as_deref().map(check_authorize_url);
    let (Some(Ok(url)), Some(port), Some(path)) =
        (url, started.loopback_port, started.redirect_path.clone())
    else {
        let _ = api.cancel_login(&started.login_id).await;
        return Err(ProviderLoginError::CouldNotStart);
    };
    let lb = match loopback::bind(port as u16).await {
        Ok(lb) => lb,
        Err(busy) => {
            let _ = api.cancel_login(&started.login_id).await;
            return Err(ProviderLoginError::PortBusy(busy));
        }
    };
    let state = url
        .query_pairs()
        .find(|(k, _)| k == "state")
        .map(|(_, v)| v.into_owned())
        .unwrap_or_default();
    open_browser(url.as_str()).map_err(|_| ProviderLoginError::CouldNotStart)?;
    let redirect = tokio::time::timeout(REDIRECT_WAIT, lb.wait(path, state))
        .await
        .map_err(|_| ProviderLoginError::TimedOut)?;
    let status = api
        .finish_login(
            &started.login_id,
            &LoginRedirect {
                redirect_url: redirect,
            },
        )
        .await
        .map_err(ProviderLoginError::Api)?;
    serde_json::to_value(status)
        .map_err(|e| ProviderLoginError::Api(ApiError::Decode(e.to_string())))
}
