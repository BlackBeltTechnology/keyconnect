//! Provider login data from the server (desktop-client "Checks on server-provided login data").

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
