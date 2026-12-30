//! Loopback redirect listener for Keycloak and provider sign-in (desktop-client "Checks on server-provided login
//! data", "Loopback port in use"; web-security E388). Binds 127.0.0.1 and ::1 on one port and nothing else;
//! only the expected path and `state` complete, anything else gets HTTP 404.

use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::time::{timeout, Duration};
use url::Url;

#[derive(Debug, PartialEq, Eq)]
pub struct PortBusy(pub u16);

impl std::fmt::Display for PortBusy {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Port {} is in use by another program", self.0)
    }
}

pub struct Loopback {
    v4: TcpListener,
    v6: TcpListener,
    port: u16,
    late_404: bool,
}

/// Port 0 picks a free port that is free on both families.
pub async fn bind(port: u16) -> Result<Loopback, PortBusy> {
    for _ in 0..20 {
        let v4 = TcpListener::bind(("127.0.0.1", port))
            .await
            .map_err(|_| PortBusy(port))?;
        let p = v4.local_addr().map_err(|_| PortBusy(port))?.port();
        match TcpListener::bind(("::1", p)).await {
            Ok(v6) => {
                return Ok(Loopback {
                    v4,
                    v6,
                    port: p,
                    late_404: false,
                })
            }
            Err(_) if port == 0 => continue,
            Err(_) => return Err(PortBusy(port)),
        }
    }
    Err(PortBusy(port))
}

/// After Cancel the listener stays this long and answers a late redirect with 404 (desktop-client "Setup wizard").
pub const LATE_404: Duration = Duration::from_secs(120);

/// Owns the sockets during `wait`. Dropped before completion (Cancel aborts the sign-in) with `late_404` set, it
/// hands them to a task that answers everything with 404 for `LATE_404`, then closes. Provider logins on a fixed
/// port leave it off so a retry can bind the port again at once.
struct Waiting(Option<(TcpListener, TcpListener)>, bool);

impl Drop for Waiting {
    fn drop(&mut self) {
        let (Some((v4, v6)), true, Ok(rt)) =
            (self.0.take(), self.1, tokio::runtime::Handle::try_current())
        else {
            return;
        };
        rt.spawn(async move {
            let _ = timeout(LATE_404, async {
                loop {
                    let accepted = tokio::select! { r = v4.accept() => r, r = v6.accept() => r };
                    if let Ok((mut sock, _)) = accepted {
                        let _ = read_target(&mut sock).await;
                        respond(&mut sock, "404 Not Found", "").await;
                    }
                }
            })
            .await;
        });
    }
}

/// Page template for the browser after the redirect: KeyConnect layout, system light/dark, self-contained (CSP,
/// no script). `page` fills it.
const TEMPLATE: &str = include_str!("done.html");

const ICON_OK: &str = r#"<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5l10 -10"/></svg>"#;
const ICON_FAIL: &str = r#"<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6l-12 12"/><path d="M6 6l12 12"/></svg>"#;
const ICON_WAIT: &str = r#"<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 7v5l3 3"/><path d="M3 12a9 9 0 1 0 18 0a9 9 0 0 0 -18 0"/></svg>"#;

/// What the browser page says (desktop-client "Sign-in outcome in the browser").
pub enum Page<'a> {
    /// Keycloak sign-in: the app has it.
    SignedIn,
    /// Keycloak sign-in the app could not finish.
    NotSignedIn { message: &'a str },
    /// Provider account connected; the email (or login) is the owner's own.
    Connected {
        name: &'a str,
        email: Option<&'a str>,
    },
    /// The server's message (same identity, denied, expired, unreachable).
    Failed { message: &'a str },
    /// The server takes longer than the page wait: the app shows the result.
    Finishing,
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#39;")
}

pub fn page(p: &Page) -> String {
    let close = "<p>You can close this tab.</p>";
    let (title, kind, icon, heading, body) = match p {
        Page::SignedIn => (
            "Signed in".to_string(),
            "done",
            ICON_OK,
            "You&#39;re signed in".to_string(),
            format!("<p>Go back to KeyConnect.</p>\n  {close}"),
        ),
        Page::NotSignedIn { message } => (
            "Not signed in".to_string(),
            "done fail",
            ICON_FAIL,
            "Not signed in".to_string(),
            format!(
                "<p>{}</p>\n  <p>Go back to KeyConnect to try again. You can close this tab.</p>",
                esc(message)
            ),
        ),
        Page::Connected { name, email } => (
            "Connected".to_string(),
            "done",
            ICON_OK,
            format!("Connected as {}", esc(&format!("'{name}'"))),
            match email {
                Some(e) => format!(
                    "<p>Account <span class=\"who\">{}</span></p>\n  {close}",
                    esc(e)
                ),
                None => close.to_string(),
            },
        ),
        Page::Failed { message } => (
            "Not connected".to_string(),
            "done fail",
            ICON_FAIL,
            "Not connected".to_string(),
            format!(
                "<p>{}</p>\n  <p>KeyConnect shows this too. You can close this tab.</p>",
                esc(message)
            ),
        ),
        Page::Finishing => (
            "Finishing".to_string(),
            "done wait",
            ICON_WAIT,
            "Finishing in KeyConnect…".to_string(),
            format!("<p>KeyConnect shows the result when the server is done.</p>\n  {close}"),
        ),
    };
    TEMPLATE
        .replace("{{TITLE}}", &title)
        .replace("{{KIND}}", kind)
        .replace("{{ICON}}", icon)
        .replace("{{HEADING}}", &heading)
        .replace("{{BODY}}", &body)
}

/// The browser's redirect request, held open until the outcome is known (`answer`).
pub struct Held(TcpStream);

impl Held {
    pub async fn answer(mut self, p: &Page<'_>) {
        respond(&mut self.0, "200 OK", &page(p)).await;
    }

    /// Runs `work` while the browser waits, then answers with its real outcome (`page_of`); past `wait` the page says
    /// that the app shows it.
    pub async fn answer_after<T>(
        self,
        wait: Duration,
        work: impl std::future::Future<Output = T>,
        page_of: impl for<'a> Fn(&'a T) -> Page<'a>,
    ) -> T {
        tokio::pin!(work);
        match timeout(wait, &mut work).await {
            Ok(r) => {
                self.answer(&page_of(&r)).await;
                r
            }
            Err(_) => {
                self.answer(&Page::Finishing).await;
                work.await
            }
        }
    }
}

async fn respond(sock: &mut TcpStream, status: &str, body: &str) {
    let msg = format!(
        "HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n{body}",
        body.len()
    );
    let _ = sock.write_all(msg.as_bytes()).await;
    let _ = sock.shutdown().await;
}

async fn read_target(sock: &mut TcpStream) -> Option<String> {
    let mut buf = Vec::with_capacity(1024);
    let mut chunk = [0u8; 1024];
    while !buf.windows(4).any(|w| w == b"\r\n\r\n") && buf.len() < 8192 {
        let n = timeout(Duration::from_secs(5), sock.read(&mut chunk))
            .await
            .ok()?
            .ok()?;
        if n == 0 {
            break;
        }
        buf.extend_from_slice(&chunk[..n]);
    }
    let head = String::from_utf8_lossy(&buf);
    let mut parts = head.lines().next()?.split(' ');
    (parts.next()? == "GET").then_some(())?;
    parts.next().map(str::to_string)
}

impl Loopback {
    pub fn port(&self) -> u16 {
        self.port
    }

    /// Keep answering 404 for `LATE_404` after a cancelled `wait` (Keycloak sign-in on an ephemeral port).
    pub fn late_404(mut self) -> Self {
        self.late_404 = true;
        self
    }

    pub fn local_addrs(&self) -> Vec<String> {
        [&self.v4, &self.v6]
            .iter()
            .filter_map(|l| l.local_addr().ok())
            .map(|a| a.to_string())
            .collect()
    }

    /// Wait for `GET <path>?state=<state>...` and return the full redirect URL. The browser's request stays open: the
    /// caller answers it with the real outcome. Drop the future to cancel.
    pub async fn wait_held(self, path: String, state: String) -> (String, Held) {
        let port = self.port;
        let mut held = Waiting(Some((self.v4, self.v6)), self.late_404);
        loop {
            let (v4, v6) = held.0.as_ref().expect("sockets held until done");
            let accepted = tokio::select! { r = v4.accept() => r, r = v6.accept() => r };
            let Ok((mut sock, _)) = accepted else {
                continue;
            };
            let Some(target) = read_target(&mut sock).await else {
                respond(&mut sock, "400 Bad Request", "").await;
                continue;
            };
            let url = Url::parse(&format!("http://localhost:{port}{target}")).ok();
            let ok = url.as_ref().is_some_and(|u| {
                u.path() == path
                    && u.query_pairs()
                        .any(|(k, v)| k == "state" && v == state.as_str())
            });
            if ok {
                held.0 = None;
                return (format!("http://localhost:{port}{target}"), Held(sock));
            }
            respond(&mut sock, "404 Not Found", "").await;
        }
    }
}
