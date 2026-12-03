//! "KeyConnect on this computer" (keep-server-on-sign-in): one fixed address, offered only when it answers a
//! KeyConnect public config over TLS the OS trusts. Never stores, signs in or tries other addresses; being local
//! is not trust (9router CVE-2026-55641 / CVE-2026-56675).
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr};
use std::time::Duration;

pub const ORIGIN: &str = "https://kc.localhost:8443";
const BUDGET: Duration = Duration::from_secs(2);
/// A public config is about 500 bytes; anything bigger is not KeyConnect.
pub const MAX_BODY: usize = 64 * 1024;

pub fn within_cap(len: usize) -> bool {
    len <= MAX_BODY
}

/// The probe's answer: the origin to offer, or none.
pub fn decide(status: u16, body: &[u8]) -> Option<String> {
    (status == 200 && crate::config::check(ORIGIN, body).is_ok()).then(|| ORIGIN.to_string())
}

/// Probe `ORIGIN`.
pub async fn probe() -> Option<String> {
    probe_at(ORIGIN).await
}

/// Probe one https origin on `kc.localhost`, pinned to loopback (no DNS or hosts entry can redirect it), native
/// roots, no redirects, no cookies, no credentials, 2 s in total. The decision is always made for `ORIGIN`.
pub async fn probe_at(origin: &str) -> Option<String> {
    let url = url::Url::parse(origin).ok()?;
    let port = url.port_or_known_default()?;
    let client = reqwest::Client::builder()
        .user_agent(concat!("KeyConnect/", env!("CARGO_PKG_VERSION")))
        .redirect(reqwest::redirect::Policy::none())
        .resolve_to_addrs(
            "kc.localhost",
            &[
                SocketAddr::from((Ipv4Addr::LOCALHOST, port)),
                SocketAddr::from((Ipv6Addr::LOCALHOST, port)),
            ],
        )
        .timeout(BUDGET)
        .connect_timeout(BUDGET)
        .build()
        .ok()?;
    let mut r = client
        .get(format!("{origin}/api/public/config"))
        .send()
        .await
        .ok()?;
    let status = r.status().as_u16();
    if r.content_length().is_some_and(|n| !within_cap(n as usize)) {
        return None;
    }
    let mut body = Vec::new();
    while let Some(chunk) = r.chunk().await.ok()? {
        body.extend_from_slice(&chunk);
        if !within_cap(body.len()) {
            return None;
        }
    }
    decide(status, &body)
}
