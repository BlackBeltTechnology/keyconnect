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

/// Shown in the browser after the redirect: KeyConnect layout, system light/dark, self-contained (CSP, no script).
const DONE_PAGE: &str = include_str!("done.html");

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

    /// Wait for `GET <path>?state=<state>...`; returns the full redirect URL. Drop the future to cancel.
    pub async fn wait(self, path: String, state: String) -> String {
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
                respond(&mut sock, "200 OK", DONE_PAGE).await;
                held.0 = None;
                return format!("http://localhost:{port}{target}");
            }
            respond(&mut sock, "404 Not Found", "").await;
        }
    }
}
