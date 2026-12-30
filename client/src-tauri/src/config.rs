//! `/api/public/config` checks before sign-in (desktop-client "Server discovery before sign-in",
//! "Server API compatibility").

use crate::api::PublicConfig;
use semver::Version;
use url::Url;

/// API version this app speaks (major.minor).
pub const APP_API_VERSION: &str = "1.0";
pub const VERSION_MISMATCH: &str = "Your server and app versions don't match";

/// Why a server could not be used (easy-first-sign-in D9); the text is what the person sees.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Why {
    NotFound,
    NoAnswer,
    Certificate,
    NotKeyConnect,
    /// Its config names an issuer on another origin: reached under an alias or by IP address.
    OtherAddress,
    Error(u16),
}

impl Why {
    /// From the text of a failed request with its causes (`api::causes`): reqwest has no kinds for these.
    pub fn of_network(e: &str) -> Self {
        if e.contains("dns error") {
            Why::NotFound
        } else if e.contains("certificate") {
            Why::Certificate
        } else if e.contains("corrupt message") {
            Why::NotKeyConnect // no TLS on that port
        } else {
            Why::NoAnswer
        }
    }
}

impl std::fmt::Display for Why {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Why::NotFound => "Address not found. Check the spelling and your internet connection.",
            Why::NoAnswer => "The server does not answer. Check the address, or try again later.",
            Why::Certificate => "This computer does not trust the server's certificate. Ask the people who run the server.",
            Why::NotKeyConnect => "There is no KeyConnect server at this address.",
            Why::OtherAddress => "This server uses another address. Take the one from your team's KeyConnect website.",
            Why::Error(status) => return write!(f, "The server has a problem (error {status}). Try again later."),
        })
    }
}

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
