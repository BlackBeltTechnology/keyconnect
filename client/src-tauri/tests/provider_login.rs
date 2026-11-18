//! L1 tests of the provider login's busy loopback port (subscription-accounts "Busy loopback port"; tasks 6.11, 6.58).
//! One test: both scenarios use the provider's fixed port 1455.

use keyconnect_desktop::api::Api;
use keyconnect_desktop::login::{self, ProviderLoginError};
use keyconnect_desktop::oidc::{Oidc, TokenResponse};
use keyconnect_desktop::tokens::{MemoryStore, Tokens};
use serde_json::json;
use std::sync::Arc;
use wiremock::matchers::{method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const LOGIN: &str = "7f0c8a52-1d2e-4c55-9a51-0d5b3e3c9a10";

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

/// Starts the login on the mock server and returns the error state the view renders.
async fn busy_state(api: &Api, device_code_fallback: bool) -> serde_json::Value {
    let mut opened = false;
    let err = login::provider_login(api, json!({"provider_id": "codex"}), |_| {
        opened = true;
        Ok(())
    })
    .await
    .err()
    .unwrap();
    assert!(!opened, "no browser opens on a busy port");
    match err {
        ProviderLoginError::PortBusy(busy) => login::port_busy_state(&busy, device_code_fallback),
        other => panic!("expected PortBusy, got {other:?}"),
    }
}

// 6.11 (#E207): port 1455 held on 127.0.0.1; definition deviceCode true / false.
// 6.58 (#X228): port 1455 free on 127.0.0.1, held on ::1; no listener left bound on 127.0.0.1.
#[tokio::test]
async fn busy_loopback_port_1455() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path("/api/app/logins"))
        .respond_with(ResponseTemplate::new(201).set_body_json(json!({
            "login_id": LOGIN, "kind": "browser",
            "authorize_url": "https://auth.openai.com/oauth/authorize?state=S",
            "loopback_port": 1455, "redirect_path": "/auth/callback", "device": null
        })))
        .mount(&server)
        .await;
    Mock::given(method("DELETE"))
        .and(path(format!("/api/app/logins/{LOGIN}")))
        .respond_with(ResponseTemplate::new(204))
        .expect(3)
        .mount(&server)
        .await;
    let api = api(&server).await;
    let msg = "Port 1455 is in use by another program";

    let v4 = std::net::TcpListener::bind("127.0.0.1:1455").expect("port 1455 free for the test");
    let with = busy_state(&api, true).await;
    assert_eq!(with["message"], msg);
    assert_eq!(with["device_code"], true);
    let without = busy_state(&api, false).await;
    assert_eq!(without["message"], msg);
    assert_eq!(without["device_code"], false);
    drop(v4);

    let v6 = std::net::TcpListener::bind("[::1]:1455").unwrap();
    let state = busy_state(&api, false).await;
    assert_eq!(state["message"], msg);
    // Nothing of ours stays on 127.0.0.1:1455.
    assert!(std::net::TcpListener::bind("127.0.0.1:1455").is_ok());
    drop(v6);
}
