//! `keyconnect://open?server=<https address>` links (desktop-client "Open in app link needs confirmation",
//! "Switching to another server"). Only the server parameter is read; everything else is dropped.

use crate::address;
use url::Url;

#[derive(Debug, PartialEq, Eq)]
pub enum LinkError {
    NotAnOpenLink,
    BadServer,
}

/// Returns the normalised server origin; never touches the network.
pub fn parse(link: &str) -> Result<String, LinkError> {
    let url = Url::parse(link).map_err(|_| LinkError::NotAnOpenLink)?;
    if url.scheme() != "keyconnect" || url.host_str() != Some("open") {
        return Err(LinkError::NotAnOpenLink);
    }
    let server = url
        .query_pairs()
        .find(|(k, _)| k == "server")
        .map(|(_, v)| v.into_owned())
        .unwrap_or_default();
    let server = Url::parse(&server).map_err(|_| LinkError::BadServer)?;
    address::origin(&server).map_err(|_| LinkError::BadServer)
}

#[derive(Debug, PartialEq, Eq)]
pub enum Next {
    /// First use of this server: ask "Connect to <host>?".
    Confirm(String),
    /// Known server, not signed in elsewhere: connect.
    Connect,
    /// Signed in to another server: ask "Switch to <host>?".
    Switch(String),
    /// Already on this server.
    Nothing,
}

pub fn decide(server: &str, current: Option<&str>, used: &[String]) -> Next {
    match current {
        Some(c) if c == server => Next::Nothing,
        Some(_) => Next::Switch(address::host(server)),
        None if used.iter().any(|u| u == server) => Next::Connect,
        None => Next::Confirm(address::host(server)),
    }
}
