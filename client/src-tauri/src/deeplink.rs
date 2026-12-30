//! `keyconnect://open?server=<https address>` links (desktop-client "Open in app link needs confirmation",
//! "Switching to another server"). Only the server and `who` (`who_code`) are read; everything else is dropped.
//! `keyconnect://signin?server=<https address>&login=<id>`: a provider sign-in started on a page (web client, plugin)
//! that this app finishes (desktop-client "Sign-in started on the website"). It holds no secret.

use crate::address;
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
use url::Url;

#[derive(Debug, PartialEq, Eq)]
pub enum LinkError {
    NotAnOpenLink,
    BadServer,
    BadLogin,
}

/// Returns the normalised server origin; never touches the network.
pub fn parse(link: &str) -> Result<String, LinkError> {
    server_of(&link_url(link, "open")?)
}

/// Hex digits of a `who` code.
const WHO_LEN: usize = 12;

/// Who is signed in on the website, to compare with an account here: the first hex digits of SHA-256 over server and
/// the server's random user id (server/web `whoCode`). It names nobody and differs per server.
pub fn who_code(server: &str, user_id: &str) -> String {
    let hash = Sha256::digest(format!("{server}|{user_id}").as_bytes());
    let hex: String = hash.iter().map(|b| format!("{b:02x}")).collect();
    hex[..WHO_LEN].into()
}

/// The `who` code of an "Open in app" link; None without one or for anything that is not such a code.
pub fn who(link: &str) -> Option<String> {
    let who = param(&link_url(link, "open").ok()?, "who");
    (who.len() == WHO_LEN && who.chars().all(|c| c.is_ascii_hexdigit())).then_some(who)
}

fn link_url(link: &str, host: &str) -> Result<Url, LinkError> {
    let url = Url::parse(link).map_err(|_| LinkError::NotAnOpenLink)?;
    if url.scheme() != "keyconnect" || url.host_str() != Some(host) {
        return Err(LinkError::NotAnOpenLink);
    }
    Ok(url)
}

fn param(url: &Url, key: &str) -> String {
    url.query_pairs()
        .find(|(k, _)| k == key)
        .map(|(_, v)| v.into_owned())
        .unwrap_or_default()
}

fn server_of(url: &Url) -> Result<String, LinkError> {
    let server = Url::parse(&param(url, "server")).map_err(|_| LinkError::BadServer)?;
    address::origin(&server).map_err(|_| LinkError::BadServer)
}

/// A provider sign-in to finish: the server that started it and the sign-in's id there.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignIn {
    pub server: String,
    pub login: String,
}

/// `signin` links; the id is a uuid, so nothing else of the link reaches a request path.
pub fn parse_signin(link: &str) -> Result<SignIn, LinkError> {
    let url = link_url(link, "signin")?;
    let login = param(&url, "login");
    if login.len() != 36 || !login.chars().all(|c| c.is_ascii_hexdigit() || c == '-') {
        return Err(LinkError::BadLogin);
    }
    Ok(SignIn {
        server: server_of(&url)?,
        login,
    })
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

/// How long the server keeps a sign-in open: an older link is not asked about any more.
pub const SIGNIN_TTL: Duration = Duration::from_secs(600);

/// The one sign-in link waiting for "Continue" (desktop-client "Sign-in started on the website"). Only `answer` hands it
/// out for a request, and only while signed in to the server it names.
#[derive(Default)]
pub struct Waiting(Option<(SignIn, Instant)>);

impl Waiting {
    /// A link arrived for `server`: what to do next. `signin` is None for a plain "Open in app" link, which replaces a
    /// waiting sign-in. Err: the note for a sign-in on a server this app never used; nothing waits then.
    pub fn receive(
        &mut self,
        server: &str,
        signin: Option<SignIn>,
        current: Option<&str>,
        used: &[String],
        now: Instant,
    ) -> Result<Next, String> {
        self.clear();
        if let Some(link) = signin {
            if current != Some(server) && !used.iter().any(|u| u == server) {
                return Err(format!(
                    "This sign-in link is for {}. You never used that server here, so nothing was opened.",
                    address::host(server)
                ));
            }
            self.0 = Some((link, now));
        }
        Ok(decide(server, current, used))
    }

    /// The link to ask about now; None while signed out or on another server, and for an old link.
    pub fn here(&self, current: Option<&str>, now: Instant) -> Option<&SignIn> {
        let (link, at) = self.0.as_ref()?;
        (current == Some(link.server.as_str()) && now.duration_since(*at) < SIGNIN_TTL)
            .then_some(link)
    }

    /// "Continue" or "Cancel": the link is answered once.
    pub fn answer(&mut self, current: Option<&str>, now: Instant) -> Option<SignIn> {
        let link = self.here(current, now).cloned();
        self.clear();
        link
    }

    pub fn clear(&mut self) {
        self.0 = None;
    }
}

/// Linux: the AppImage this start registers for `keyconnect://`. None outside an AppImage (`$APPIMAGE` inherited from
/// another one has a foreign `$APPDIR`) and where the .deb's own entry (`system_entry`) handles the scheme.
pub fn appimage_target(
    appimage: Option<PathBuf>,
    appdir: Option<PathBuf>,
    exe: &Path,
    system_entry: &Path,
) -> Option<PathBuf> {
    appimage.filter(|_| appdir.is_some_and(|d| exe.starts_with(d)) && !system_entry.exists())
}

/// The entry's command for `appimage`. xdg-open without a desktop environment cannot run a quoted command, so only a
/// path with a space or another special character is quoted.
fn exec_line(appimage: &Path) -> String {
    let path = appimage.display().to_string();
    if path
        .chars()
        .all(|c| c.is_alphanumeric() || "/._+@-".contains(c))
    {
        format!("Exec={path} %u")
    } else {
        format!("Exec=\"{path}\" %u")
    }
}

/// The user's handler entry already hands links to `appimage`.
pub fn entry_opens(entry: &str, appimage: &Path) -> bool {
    let exec = exec_line(appimage);
    entry.lines().any(|l| l == exec)
}

/// The deep-link plugin's entry with that command and the app's icon (its template has none); none when nothing changes.
pub fn dress_entry(entry: &str, appimage: &Path, icon: &Path) -> Option<String> {
    let mut lines: Vec<String> = entry
        .lines()
        .map(|l| {
            if l.starts_with("Exec=") {
                exec_line(appimage)
            } else {
                l.to_string()
            }
        })
        .collect();
    if !lines.iter().any(|l| l.starts_with("Icon=")) {
        lines.push(format!("Icon={}", icon.display()));
    }
    let done = lines.join("\n") + "\n";
    (done != entry).then_some(done)
}
