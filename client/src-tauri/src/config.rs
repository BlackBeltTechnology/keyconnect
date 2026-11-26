//! `/api/public/config` checks before sign-in (desktop-client "Server discovery before sign-in",
//! "Server API compatibility").

use crate::api::PublicConfig;
use semver::Version;
use url::Url;

/// API version this app speaks (major.minor).
pub const APP_API_VERSION: &str = "1.0";
pub const VERSION_MISMATCH: &str = "Your server and app versions don't match";
pub const SERVER_UNUSABLE: &str = "This server could not be used";

#[derive(Debug, PartialEq, Eq)]
pub enum ConfigError {
    Unreadable,
    Issuer,
}

/// Parse the config body and accept it only if the issuer is `https://<same host[:port]>/auth/...`.
pub fn check(server: &str, body: &[u8]) -> Result<PublicConfig, ConfigError> {
    let cfg: PublicConfig = serde_json::from_slice(body).map_err(|_| ConfigError::Unreadable)?;
    check_issuer(server, &cfg)?;
    Ok(cfg)
}

/// The issuer must be `https://<same host[:port]>/auth/...`.
pub fn check_issuer(server: &str, cfg: &PublicConfig) -> Result<(), ConfigError> {
    check_issuer_str(server, &cfg.issuer)
}

/// Same check for an issuer remembered in the settings file (desktop-keep-login).
pub fn check_issuer_str(server: &str, issuer: &str) -> Result<(), ConfigError> {
    let issuer = Url::parse(issuer).map_err(|_| ConfigError::Issuer)?;
    let server = Url::parse(server).map_err(|_| ConfigError::Issuer)?;
    // https only; plain http is accepted for a loopback server (local dev and test stacks), never typed by users
    // (`address::normalise` refuses http).
    let secure = server.scheme() == "https"
        || (server.scheme() == "http"
            && matches!(server.host_str(), Some("127.0.0.1" | "localhost" | "[::1]")));
    let same_origin = secure
        && issuer.scheme() == server.scheme()
        && issuer.host_str() == server.host_str()
        && issuer.port_or_known_default() == server.port_or_known_default()
        && issuer.username().is_empty();
    if !same_origin || !issuer.path().starts_with("/auth/") {
        return Err(ConfigError::Issuer);
    }
    Ok(())
}

#[derive(Debug, PartialEq, Eq)]
pub enum Compat {
    Works,
    Mismatch,
}

fn major(v: &str) -> Option<&str> {
    v.split('.').next().filter(|m| !m.is_empty())
}

/// Same API major works (using only the listed features); a different major does not.
pub fn compat(app_api: &str, server_api: &str) -> Compat {
    match (major(app_api), major(server_api)) {
        (Some(a), Some(s)) if a == s => Compat::Works,
        _ => Compat::Mismatch,
    }
}

/// True when this app is older than the server's `minAppVersion` (numeric compare).
pub fn below_min(app: &str, min: &str) -> bool {
    match (Version::parse(app), Version::parse(min)) {
        (Ok(a), Ok(m)) => a < m,
        _ => true,
    }
}
