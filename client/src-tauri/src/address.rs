//! Typed server address rules (desktop-client "Typed server address rules", gap answer G52).

use url::Url;

#[derive(Debug, PartialEq, Eq)]
pub enum AddressError {
    Empty,
    NotHttps,
    Invalid,
}

/// `https://` assumed without a scheme, `http://` refused, port kept, path and slash dropped, host lowercased.
pub fn normalise(typed: &str) -> Result<String, AddressError> {
    let t = typed.trim();
    if t.is_empty() {
        return Err(AddressError::Empty);
    }
    let with_scheme = if t.contains("://") {
        t.to_string()
    } else {
        format!("https://{t}")
    };
    let url = Url::parse(&with_scheme).map_err(|_| AddressError::Invalid)?;
    origin(&url)
}

/// `https://host[:port]` of an https URL without credentials; anything else is refused.
pub fn origin(url: &Url) -> Result<String, AddressError> {
    if url.scheme() != "https" {
        return Err(AddressError::NotHttps);
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err(AddressError::Invalid);
    }
    let host = url
        .host_str()
        .filter(|h| !h.is_empty())
        .ok_or(AddressError::Invalid)?;
    Ok(match url.port() {
        Some(p) => format!("https://{}:{p}", host.to_ascii_lowercase()),
        None => format!("https://{}", host.to_ascii_lowercase()),
    })
}

/// Host name shown to the user ("Connect to <host>?").
pub fn host(server: &str) -> String {
    Url::parse(server)
        .ok()
        .and_then(|u| u.host_str().map(str::to_string))
        .unwrap_or_default()
}
