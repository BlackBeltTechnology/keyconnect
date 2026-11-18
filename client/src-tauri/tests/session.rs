//! L1 tests of the connect / sign-in / sign-out flows against a mock server and Keycloak
//! (tasks 12.3; client halves of 12.9, 12.66, 12.75).

use keyconnect_desktop::session::{self, ConnectError};
use keyconnect_desktop::tokens::{MemoryStore, SecretStore};
use std::sync::Arc;
use wiremock::matchers::{method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const ISSUER_PATH: &str = "/auth/realms/keyconnect";

fn config(server: &str) -> serde_json::Value {
    serde_json::json!({"issuer": format!("{server}{ISSUER_PATH}"), "web_client_id": "kc-web", "desktop_client_id": "kc-desktop",
        "api_version": "1.0", "min_app_version": "0.0.0", "features": ["asks"], "update_manifest_url": format!("{server}/updates/latest.json")})
}

// 12.66 (#X406) client half: 500, invalid JSON, connection refused: the server could not be used.
#[tokio::test]
async fn unusable_config_starts_no_sign_in() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(500))
        .up_to_n_times(1)
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_string("{not json"))
        .mount(&server)
        .await;
    // wiremock serves http; discovery is given the origin as-is (normalise() is what refuses http).
    assert!(matches!(
        session::discover(&server.uri()).await,
        Err(ConnectError::Unusable)
    ));
    assert!(matches!(
        session::discover(&server.uri()).await,
        Err(ConnectError::Unusable)
    ));
    assert!(matches!(
        session::discover("http://127.0.0.1:9").await,
        Err(ConnectError::Unusable)
    ));
}

// Major mismatch and minAppVersion are reported, not hidden.
#[tokio::test]
async fn version_rules_on_discover() {
    let server = MockServer::start().await;
    let mut cfg = config(&server.uri());
    cfg["api_version"] = "2.0".into();
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_json(cfg))
        .up_to_n_times(1)
        .mount(&server)
        .await;
    let mut cfg = config(&server.uri());
    cfg["min_app_version"] = "99.0.0".into();
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_json(cfg))
        .mount(&server)
        .await;
    assert!(matches!(
        session::discover(&server.uri()).await,
        Err(ConnectError::Mismatch)
    ));
    let ok = session::discover(&server.uri()).await.unwrap();
    assert!(ok.must_update);
}

// 12.9 (#E444) client half: authorize has S256 + offline_access; token request has code_verifier and no secret;
// the device label goes to PUT /api/app/device.
#[tokio::test]
async fn pkce_sign_in_with_offline_access() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt"}),
        ))
        .expect(1)
        .mount(&server)
        .await;
    Mock::given(method("PUT"))
        .and(path("/api/app/device"))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"device_id": "6f1c5a1e-0000-4000-8000-000000000001"}),
        ))
        .expect(1)
        .mount(&server)
        .await;
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let seen = Arc::new(std::sync::Mutex::new(String::new()));
    let seen2 = seen.clone();
    // The "browser": records the authorize URL and follows the redirect with a code.
    let open = move |authorize: String| {
        *seen2.lock().unwrap() = authorize.clone();
        let u = url::Url::parse(&authorize).unwrap();
        let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
        tokio::spawn(async move {
            let cb = format!("{}?state={}&code=the-code", q["redirect_uri"], q["state"]);
            reqwest::get(cb).await.unwrap();
        });
        Ok(())
    };
    let s = session::sign_in(
        &server.uri(),
        &cfg,
        store.clone(),
        "Ana's MacBook Pro ☕",
        open,
    )
    .await
    .unwrap();
    assert!(s.tokens.has_session().await);
    assert_eq!(store.get(&server.uri()).unwrap().as_deref(), Some("rt"));

    let authorize = url::Url::parse(&seen.lock().unwrap()).unwrap();
    let q: std::collections::HashMap<_, _> = authorize.query_pairs().into_owned().collect();
    assert_eq!(
        authorize.path(),
        format!("{ISSUER_PATH}/protocol/openid-connect/auth")
    );
    assert_eq!(q["code_challenge_method"], "S256");
    assert!(q["scope"].split(' ').any(|s| s == "offline_access"));
    assert_eq!(q["client_id"], "kc-desktop");
    assert!(q["redirect_uri"].starts_with("http://127.0.0.1:"));

    let reqs = server.received_requests().await.unwrap();
    let token = reqs
        .iter()
        .find(|r| r.url.path().ends_with("/token"))
        .unwrap();
    let form = String::from_utf8_lossy(&token.body);
    assert!(
        form.contains("code_verifier=")
            && form.contains("code=the-code")
            && !form.contains("client_secret")
    );
    let device = reqs
        .iter()
        .find(|r| r.url.path() == "/api/app/device")
        .unwrap();
    let body: serde_json::Value = serde_json::from_slice(&device.body).unwrap();
    assert_eq!(body["label"], "Ana's MacBook Pro ☕");
    assert_eq!(body["app_version"], env!("CARGO_PKG_VERSION"));
}

// 12.75 (#X447) client half: offline sign-out forgets tokens at once and revokes when the server is back.
#[tokio::test]
async fn offline_sign_out_retries_revoke() {
    use keyconnect_desktop::oidc::{Oidc, TokenResponse};
    use keyconnect_desktop::tokens::Tokens;
    let server = MockServer::start().await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let tokens = Arc::new(Tokens::new(
        Oidc::new(&format!("{}{ISSUER_PATH}", server.uri()), "kc-desktop"),
        store.clone(),
        "k",
    ));
    tokens
        .signed_in(TokenResponse {
            access_token: "at".into(),
            expires_in: 300,
            refresh_token: Some("rt-off".into()),
        })
        .await;
    let api = Arc::new(keyconnect_desktop::api::Api::new(
        &server.uri(),
        Some(tokens.clone()),
    ));
    // Server down first (503 on revoke), then back.
    Mock::given(method("POST"))
        .and(path(format!(
            "{ISSUER_PATH}/protocol/openid-connect/revoke"
        )))
        .respond_with(ResponseTemplate::new(503))
        .up_to_n_times(2)
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!(
            "{ISSUER_PATH}/protocol/openid-connect/revoke"
        )))
        .respond_with(ResponseTemplate::new(200))
        .expect(1)
        .mount(&server)
        .await;
    let retry = session::sign_out(api, std::time::Duration::from_millis(50)).await;
    assert!(!tokens.has_session().await);
    assert_eq!(store.get("k").unwrap(), None);
    tokio::time::timeout(std::time::Duration::from_secs(3), retry.unwrap())
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    let revokes = server
        .received_requests()
        .await
        .unwrap()
        .into_iter()
        .filter(|r| r.url.path().ends_with("/revoke"))
        .count();
    assert_eq!(revokes, 3);
}
