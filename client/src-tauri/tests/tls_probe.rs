//! Opt-in probe: the app's HTTP client trusts the operating system's certificate store (a self-hosted server
//! behind a company or local CA). Set `KC_TLS_PROBE_URL=https://<server>/api/public/config` with that CA
//! trusted by the OS; skipped otherwise.
use keyconnect_desktop::api::http_client;

#[tokio::test]
async fn os_trusted_ca_is_accepted() {
    let Ok(url) = std::env::var("KC_TLS_PROBE_URL") else {
        return;
    };
    let r = http_client(None)
        .get(&url)
        .send()
        .await
        .expect("TLS with an OS-trusted CA");
    assert!(r.status().is_success(), "{}", r.status());
}
