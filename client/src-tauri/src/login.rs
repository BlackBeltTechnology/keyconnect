//! Provider login from the app (desktop-client "Connect a subscription", "Checks on server-provided login data",
//! "Loopback port in use").

use crate::api::{Api, ApiError, LoginRedirect, LoginStarted, LoginStatus};
use crate::loopback::{self, Page, PortBusy};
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

/// How long the browser's redirect waits for the server's answer before the page says "Finishing in KeyConnect…".
pub const PAGE_WAIT: Duration = Duration::from_secs(20);

/// Connect a provider account (desktop-client "Connect a subscription"): the server runs the OAuth flow; the app
/// only opens the authorize URL, catches the redirect on the provider's loopback port and posts the full redirect
/// URL back. Device code logins return `LoginStarted` for the view to show the code.
pub async fn provider_login(
    api: &Api,
    body: Value,
    open_browser: impl FnOnce(&str) -> Result<(), String>,
) -> Result<Value, ProviderLoginError> {
    provider_login_within(api, body, open_browser, PAGE_WAIT).await
}

/// The browser page for the server's answer (desktop-client "Sign-in outcome in the browser").
fn outcome_page(r: &Result<LoginStatus, ApiError>) -> Page<'_> {
    match r {
        Ok(s) if s.status == "done" => Page::Connected {
            name: s.account_label.as_deref().unwrap_or("your account"),
            email: s.account_email.as_deref(),
        },
        Ok(s) => Page::Failed {
            message: s.message.as_deref().unwrap_or(match s.status.as_str() {
                "denied" => "Sign-in was denied",
                "expired" => "This sign-in expired. Start again.",
                _ => "Sign-in did not finish",
            }),
        },
        Err(ApiError::Http {
            detail: Some(d), ..
        }) => Page::Failed {
            message: &d.message,
        },
        Err(ApiError::Network(_)) => Page::Failed {
            message: "The server cannot be reached",
        },
        Err(_) => Page::Failed {
            message: "Sign-in did not finish",
        },
    }
}

/// `provider_login` with the page wait as a parameter (tests).
pub async fn provider_login_within(
    api: &Api,
    body: Value,
    open_browser: impl FnOnce(&str) -> Result<(), String>,
    page_wait: Duration,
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
    let result = catch_redirect(api, &started, open_browser, page_wait).await;
    if let Err(ProviderLoginError::CouldNotStart | ProviderLoginError::PortBusy(_)) = result {
        let _ = api.cancel_login(&started.login_id).await;
    }
    result
}

/// Finish a sign-in that a page started (`keyconnect://signin`, after the person confirmed). The server answers 403
/// when somebody else started it: then no browser opens. On an error the sign-in stays open, so the page's "Paste the
/// address instead" still works.
pub async fn page_login(
    api: &Api,
    login: &str,
    open_browser: impl FnOnce(&str) -> Result<(), String>,
) -> Result<Value, ProviderLoginError> {
    let started: LoginStarted = serde_json::from_value(
        api.proxy("GET", &format!("/api/app/logins/{login}/page"), None)
            .await
            .map_err(ProviderLoginError::Api)?,
    )
    .map_err(|e| ProviderLoginError::Api(ApiError::Decode(e.to_string())))?;
    catch_redirect(api, &started, open_browser, PAGE_WAIT).await
}

/// Listen on the provider's port, open its sign-in and post the redirect to the server `api` is signed in to.
async fn catch_redirect(
    api: &Api,
    started: &LoginStarted,
    open_browser: impl FnOnce(&str) -> Result<(), String>,
    page_wait: Duration,
) -> Result<Value, ProviderLoginError> {
    let url = started.authorize_url.as_deref().map(check_authorize_url);
    let (Some(Ok(url)), Some(port), Some(path)) =
        (url, started.loopback_port, started.redirect_path.clone())
    else {
        return Err(ProviderLoginError::CouldNotStart);
    };
    let lb = loopback::bind(port as u16)
        .await
        .map_err(ProviderLoginError::PortBusy)?;
    let state = url
        .query_pairs()
        .find(|(k, _)| k == "state")
        .map(|(_, v)| v.into_owned())
        .unwrap_or_default();
    open_browser(url.as_str()).map_err(|_| ProviderLoginError::CouldNotStart)?;
    let (redirect, held) = tokio::time::timeout(REDIRECT_WAIT, lb.wait_held(path, state))
        .await
        .map_err(|_| ProviderLoginError::TimedOut)?;
    let body = LoginRedirect {
        redirect_url: redirect,
    };
    let finish = api.finish_login(&started.login_id, &body);
    tokio::pin!(finish);
    // The browser keeps waiting for the real outcome; past `page_wait` it is told the app shows it.
    let result = match tokio::time::timeout(page_wait, &mut finish).await {
        Ok(r) => {
            held.answer(&outcome_page(&r)).await;
            r
        }
        Err(_) => {
            held.answer(&Page::Finishing).await;
            finish.await
        }
    };
    let status = result.map_err(ProviderLoginError::Api)?;
    serde_json::to_value(status)
        .map_err(|e| ProviderLoginError::Api(ApiError::Decode(e.to_string())))
}
