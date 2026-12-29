//! L1 tests of the real sign-in outcome (desktop-client "Sign-in outcome in the browser"): the loopback holds the
//! browser's redirect until the server finished the login, then shows "Connected as '<name>'" or the server's
//! message; after the page wait it says "Finishing in KeyConnect…" and the app shows the result.

use keyconnect_desktop::api::Api;
use keyconnect_desktop::login::{self, ProviderLoginError};
use keyconnect_desktop::loopback::{self, Page};
use keyconnect_desktop::oidc::{Oidc, TokenResponse};
use keyconnect_desktop::tokens::{MemoryStore, Tokens};
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::task::JoinHandle;
use wiremock::matchers::{method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const LOGIN: &str = "1b6f3f1e-9a0c-4b8e-8d61-3a2f6f0c7e21";

async fn api(server: &MockServer) -> Api {
    let oidc = Oidc::new(
        &format!("{}/auth/realms/keyconnect", server.uri()),
        "kc-desktop",
    );
    let tokens = Arc::new(Tokens::new(oidc, Arc::new(MemoryStore::default()), "srv"));
    tokens
        .signed_in(TokenResponse {
            access_token: "at-1".into(),
            expires_in: 300,
            refresh_token: Some("rt-1".into()),
        })
        .await;
    Api::new(&server.uri(), Some(tokens))
}

fn free_port() -> u16 {
    std::net::TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port()
}

async fn get(port: u16, target: &str) -> String {
    let mut s = tokio::net::TcpStream::connect(("127.0.0.1", port))
        .await
        .unwrap();
    s.write_all(format!("GET {target} HTTP/1.1\r\nHost: localhost\r\n\r\n").as_bytes())
        .await
        .unwrap();
    let mut buf = String::new();
    s.read_to_string(&mut buf).await.unwrap();
    buf
}

/// The server's `POST /api/app/logins` and the redirect answer; returns the login result and the browser's page.
async fn run(
    finish: ResponseTemplate,
    page_wait: Duration,
) -> (Result<Value, ProviderLoginError>, String) {
    let server = MockServer::start().await;
    let port = free_port();
    Mock::given(method("POST"))
        .and(path("/api/app/logins"))
        .respond_with(ResponseTemplate::new(201).set_body_json(json!({
            "login_id": LOGIN, "kind": "browser",
            "authorize_url": "https://claude.ai/oauth/authorize?state=S1",
            "loopback_port": port, "redirect_path": "/callback", "device": null
        })))
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!("/api/app/logins/{LOGIN}/redirect")))
        .respond_with(finish)
        .mount(&server)
        .await;
    let api = api(&server).await;
    let mut browser: Option<JoinHandle<String>> = None;
    let r = login::provider_login_within(
        &api,
        json!({"provider_id": "claude", "label": "Claude2"}),
        |_url| {
            browser = Some(tokio::spawn(get(port, "/callback?state=S1&code=c")));
            Ok(())
        },
        page_wait,
    )
    .await;
    let page = browser.unwrap().await.unwrap();
    assert!(page.starts_with("HTTP/1.1 200"), "{page}");
    (r, page.split("\r\n\r\n").nth(1).unwrap().to_string())
}

fn status(status: &str, message: Option<&str>, label: Option<&str>, email: Option<&str>) -> Value {
    json!({"login_id": LOGIN, "status": status, "account_id": null, "message": message,
           "account_label": label, "account_email": email})
}

fn self_contained(body: &str) {
    assert!(body.starts_with("<!doctype html>"));
    assert!(body.contains("default-src 'none'"));
    assert!(body.contains("prefers-color-scheme: dark"));
    assert!(!body.contains("<script") && !body.contains("http://") && !body.contains("https://"));
}

#[tokio::test]
async fn connected_page_names_the_account_and_its_email() {
    let ok = status("done", None, Some("Claude2"), Some("bob@example.com"));
    let (r, body) = run(
        ResponseTemplate::new(200).set_body_json(ok),
        Duration::from_secs(20),
    )
    .await;
    assert_eq!(r.unwrap()["status"], "done");
    self_contained(&body);
    assert!(body.contains("Connected as &#39;Claude2&#39;"), "{body}");
    assert!(body.contains("bob@example.com"));
    assert!(body.contains("You can close this tab"));
}

#[tokio::test]
async fn same_identity_page_shows_the_servers_message() {
    let msg = "This Claude account (bob@example.com) is already connected as 'Claude1'. To add another one, \
               sign out of claude.ai in your browser first, or use another browser profile.";
    let (r, body) = run(
        ResponseTemplate::new(200).set_body_json(status("failed", Some(msg), None, None)),
        Duration::from_secs(20),
    )
    .await;
    let v = r.unwrap();
    assert_eq!(
        (v["status"].as_str(), v["message"].as_str()),
        (Some("failed"), Some(msg))
    );
    self_contained(&body);
    assert!(body.contains("<title>Not connected · KeyConnect</title>"));
    assert!(body.contains(
        "This Claude account (bob@example.com) is already connected as &#39;Claude1&#39;."
    ));
    assert!(!body.contains("You&#39;re signed in") && !body.contains("You're signed in"));
}

#[tokio::test]
async fn denied_and_expired_pages() {
    for (st, text) in [
        ("denied", "Sign-in was denied"),
        ("expired", "This sign-in expired. Start again."),
    ] {
        let (_, body) = run(
            ResponseTemplate::new(200).set_body_json(status(st, None, None, None)),
            Duration::from_secs(20),
        )
        .await;
        assert!(body.contains(text), "{st}: {body}");
    }
}

#[tokio::test]
async fn server_error_page_and_app_error() {
    let refused = json!({"error": {"type": "keyconnect_conflict", "message": "This sign-in is no longer open. Start again.", "code": 409}});
    let (r, body) = run(
        ResponseTemplate::new(409).set_body_json(refused),
        Duration::from_secs(20),
    )
    .await;
    assert!(matches!(r, Err(ProviderLoginError::Api(_))));
    assert!(body.contains("This sign-in is no longer open. Start again."));
}

#[tokio::test]
async fn slow_server_page_says_finishing_and_the_app_gets_the_result() {
    let ok = status("done", None, Some("Claude2"), None);
    let (r, body) = run(
        ResponseTemplate::new(200)
            .set_body_json(ok)
            .set_delay(Duration::from_millis(800)),
        Duration::from_millis(100),
    )
    .await;
    assert!(body.contains("Finishing in KeyConnect"), "{body}");
    assert_eq!(r.unwrap()["status"], "done");
}

#[test]
fn pages_escape_text_and_keep_the_keycloak_sign_in_page() {
    let p = loopback::page(&Page::Failed {
        message: "<script>alert(1)</script> & \"x\"",
    });
    assert!(p.contains("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;x&quot;"));
    assert!(!p.contains("<script"));
    let signed_in = loopback::page(&Page::SignedIn);
    assert!(signed_in.contains("<title>Signed in · KeyConnect</title>"));
    assert!(signed_in.contains("KeyConnect comes back on its own"));
    let c = loopback::page(&Page::Connected {
        name: "Work",
        email: None,
    });
    assert!(c.contains("Connected as &#39;Work&#39;") && !c.contains("{{"));
}

/// The page's sign-in (task 8.22) on a server answering `page`; returns the result and whether a browser opened.
async fn run_page(page: ResponseTemplate, port: u16) -> (Result<Value, ProviderLoginError>, bool) {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path(format!("/api/app/logins/{LOGIN}/page")))
        .respond_with(page)
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!("/api/app/logins/{LOGIN}/redirect")))
        .respond_with(ResponseTemplate::new(200).set_body_json(status(
            "done",
            None,
            Some("Team Claude"),
            None,
        )))
        .mount(&server)
        .await;
    // The page's sign-in is never cancelled by the app: "Paste the address instead" still works.
    Mock::given(method("DELETE"))
        .respond_with(ResponseTemplate::new(204))
        .expect(0)
        .mount(&server)
        .await;
    let api = api(&server).await;
    let mut opened = false;
    let r = login::page_login(&api, LOGIN, |_| {
        opened = true;
        tokio::spawn(get(port, "/callback?state=S1&code=c"));
        Ok(())
    })
    .await;
    (r, opened)
}

fn page_body(port: u16) -> ResponseTemplate {
    ResponseTemplate::new(200).set_body_json(json!({
        "login_id": LOGIN, "kind": "browser",
        "authorize_url": "https://claude.ai/oauth/authorize?state=S1",
        "loopback_port": port, "redirect_path": "/callback", "device": null,
        "provider_name": "Claude", "account_name": "Team Claude", "group_name": "platform",
        "sign_in_again": false
    }))
}

#[tokio::test]
async fn page_sign_in_is_caught_and_posted() {
    let port = free_port();
    let (r, opened) = run_page(page_body(port), port).await;
    assert!(opened);
    assert_eq!(r.unwrap()["status"], "done");
}

#[tokio::test]
async fn page_sign_in_of_someone_else_opens_nothing() {
    let refused = ResponseTemplate::new(403).set_body_json(json!({"error": {
        "message": "Someone else started this sign-in.", "type": "keyconnect_forbidden", "code": "403"
    }}));
    let (r, opened) = run_page(refused, free_port()).await;
    assert!(!opened);
    assert!(matches!(
        r,
        Err(ProviderLoginError::Api(
            keyconnect_desktop::api::ApiError::Http { status: 403, .. }
        ))
    ));
}

#[tokio::test]
async fn page_sign_in_on_a_busy_port_stays_open_for_pasting() {
    let held = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = held.local_addr().unwrap().port();
    let (r, opened) = run_page(page_body(port), port).await;
    assert!(!opened);
    assert!(matches!(r, Err(ProviderLoginError::PortBusy(_))));
}
