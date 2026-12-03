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
        false,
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

/* ---------- desktop-keep-login: resume at start ---------- */

use keyconnect_desktop::session::ResumeOutcome;
use keyconnect_desktop::tokens::StoreError;

const DESKTOP: &str = "kc-desktop";

/// A store holding `rt-stored` for `server`.
fn stored(server: &str) -> Arc<dyn SecretStore> {
    let s = MemoryStore::default();
    s.set(server, "rt-stored").unwrap();
    Arc::new(s)
}

/// The OS keychain refusing every read.
struct LockedKeychain;
impl SecretStore for LockedKeychain {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        Err(StoreError("user interaction is not allowed".into()))
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        Ok(())
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        Ok(())
    }
}

async fn serve_config(server: &MockServer, cfg: serde_json::Value) {
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_json(cfg))
        .mount(server)
        .await;
}

async fn config_reads(server: &MockServer) -> usize {
    server
        .received_requests()
        .await
        .unwrap()
        .iter()
        .filter(|r| r.url.path() == "/api/public/config")
        .count()
}

fn pair(server: &str) -> Option<(String, String)> {
    Some((format!("{server}{ISSUER_PATH}"), DESKTOP.into()))
}

// (a) Remembered values and a stored session: resumed, nothing new to remember, one config read.
#[tokio::test]
async fn resume_with_remembered_values() {
    let server = MockServer::start().await;
    serve_config(&server, config(&server.uri())).await;
    let out = session::resume(&server.uri(), pair(&server.uri()), stored(&server.uri())).await;
    let ResumeOutcome::Resumed(r) = out else {
        panic!("not resumed")
    };
    assert!(r.remember.is_none());
    assert!(!r.must_update);
    assert_eq!(r.features, vec!["asks"]);
    assert!(r.conn.tokens.has_session().await);
    assert_eq!(config_reads(&server).await, 1);
}

// (b) Install from before the fix: no remembered values; they come from the config read at start.
#[tokio::test]
async fn resume_repairs_missing_values_from_config() {
    let server = MockServer::start().await;
    serve_config(&server, config(&server.uri())).await;
    let ResumeOutcome::Resumed(r) =
        session::resume(&server.uri(), None, stored(&server.uri())).await
    else {
        panic!("not resumed")
    };
    let cfg = r.remember.expect("values to remember");
    assert_eq!(cfg.issuer, format!("{}{ISSUER_PATH}", server.uri()));
    assert_eq!(cfg.desktop_client_id, DESKTOP);
    assert_eq!(config_reads(&server).await, 1);
}

// (c) Same install while the server is down: sign-in step, the stored token is kept for the next start.
#[tokio::test]
async fn resume_repair_with_server_down_keeps_token() {
    let server = "http://127.0.0.1:9";
    let store = stored(server);
    let out = session::resume(server, None, store.clone()).await;
    assert!(matches!(
        out,
        ResumeOutcome::NeedsSignIn {
            keychain_unreadable: false
        }
    ));
    assert_eq!(store.get(server).unwrap().as_deref(), Some("rt-stored"));
}

// Server down with remembered values: resumed offline (the footer shows the connection state).
#[tokio::test]
async fn resume_offline_with_remembered_values() {
    let server = "http://127.0.0.1:9";
    let ResumeOutcome::Resumed(r) = session::resume(server, pair(server), stored(server)).await
    else {
        panic!("not resumed")
    };
    assert!(r.remember.is_none());
    assert!(!r.must_update);
    assert!(r.conn.tokens.has_session().await);
}

// (d) A remembered issuer on another host is never used: the stored token goes only to the config's issuer.
#[tokio::test]
async fn resume_ignores_issuer_on_another_host() {
    let server = MockServer::start().await;
    let other = MockServer::start().await;
    serve_config(&server, config(&server.uri())).await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt2"}),
        ))
        .expect(1)
        .mount(&server)
        .await;
    let remembered = Some((format!("{}{ISSUER_PATH}", other.uri()), DESKTOP.to_string()));
    let ResumeOutcome::Resumed(r) =
        session::resume(&server.uri(), remembered, stored(&server.uri())).await
    else {
        panic!("not resumed")
    };
    assert_eq!(
        r.remember.expect("valid values").issuer,
        format!("{}{ISSUER_PATH}", server.uri())
    );
    assert_eq!(r.conn.tokens.access_token().await.unwrap(), "at");
    assert!(other.received_requests().await.unwrap().is_empty());
}

// Remembered issuer on another host and the server down: nothing usable, sign-in step, token kept, no request.
#[tokio::test]
async fn resume_bad_issuer_and_server_down() {
    let other = MockServer::start().await;
    let server = "http://127.0.0.1:9";
    let store = stored(server);
    let remembered = Some((format!("{}{ISSUER_PATH}", other.uri()), DESKTOP.to_string()));
    let out = session::resume(server, remembered, store.clone()).await;
    assert!(matches!(out, ResumeOutcome::NeedsSignIn { .. }));
    assert_eq!(store.get(server).unwrap().as_deref(), Some("rt-stored"));
    assert!(other.received_requests().await.unwrap().is_empty());
}

// A server that changed its client id: the config's values win and are remembered.
#[tokio::test]
async fn resume_takes_changed_client_id_from_config() {
    let server = MockServer::start().await;
    let mut cfg = config(&server.uri());
    cfg["desktop_client_id"] = "kc-desktop-2".into();
    serve_config(&server, cfg).await;
    let ResumeOutcome::Resumed(r) =
        session::resume(&server.uri(), pair(&server.uri()), stored(&server.uri())).await
    else {
        panic!("not resumed")
    };
    assert_eq!(r.remember.unwrap().desktop_client_id, "kc-desktop-2");
}

// (e) Different API major: versions don't match, the stored token is kept.
#[tokio::test]
async fn resume_mismatch_keeps_token() {
    let server = MockServer::start().await;
    let mut cfg = config(&server.uri());
    cfg["api_version"] = "2.0".into();
    serve_config(&server, cfg).await;
    let store = stored(&server.uri());
    for remembered in [None, pair(&server.uri())] {
        let out = session::resume(&server.uri(), remembered, store.clone()).await;
        assert!(matches!(out, ResumeOutcome::Mismatch));
    }
    assert_eq!(
        store.get(&server.uri()).unwrap().as_deref(),
        Some("rt-stored")
    );
}

// (f) Below minAppVersion: resumed latched to must-update.
#[tokio::test]
async fn resume_below_min_app_version_must_update() {
    let server = MockServer::start().await;
    let mut cfg = config(&server.uri());
    cfg["min_app_version"] = "99.0.0".into();
    serve_config(&server, cfg).await;
    let ResumeOutcome::Resumed(r) =
        session::resume(&server.uri(), None, stored(&server.uri())).await
    else {
        panic!("not resumed")
    };
    assert!(r.must_update);
}

// (g) No stored session: sign-in step without any request to the server.
#[tokio::test]
async fn resume_without_session_makes_no_request() {
    let server = MockServer::start().await;
    serve_config(&server, config(&server.uri())).await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    for remembered in [None, pair(&server.uri())] {
        let out = session::resume(&server.uri(), remembered, store.clone()).await;
        assert!(matches!(
            out,
            ResumeOutcome::NeedsSignIn {
                keychain_unreadable: false
            }
        ));
    }
    assert!(server.received_requests().await.unwrap().is_empty());
}

// (h) The keychain refuses the read: sign-in step with the keychain notice, not a silent "no session".
#[tokio::test]
async fn resume_keychain_unreadable() {
    let server = MockServer::start().await;
    serve_config(&server, config(&server.uri())).await;
    let out = session::resume(&server.uri(), pair(&server.uri()), Arc::new(LockedKeychain)).await;
    assert!(matches!(
        out,
        ResumeOutcome::NeedsSignIn {
            keychain_unreadable: true
        }
    ));
    assert!(server.received_requests().await.unwrap().is_empty());
}

/* ---------- desktop-keep-login: a new sign-in replaces the stored session ---------- */

/// Sign in against `server` (token endpoint returns `rt-new`) with `rt-old` already stored.
async fn sign_in_over_old(
    server: &MockServer,
    revoke_status: u16,
) -> (session::Connected, Arc<dyn SecretStore>) {
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt-new"}),
        ))
        .mount(server)
        .await;
    Mock::given(method("PUT"))
        .and(path("/api/app/device"))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"device_id": "6f1c5a1e-0000-4000-8000-000000000001"}),
        ))
        .mount(server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!(
            "{ISSUER_PATH}/protocol/openid-connect/revoke"
        )))
        .respond_with(ResponseTemplate::new(revoke_status))
        .mount(server)
        .await;
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set(&server.uri(), "rt-old").unwrap();
    let open = move |authorize: String| {
        let u = url::Url::parse(&authorize).unwrap();
        let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
        tokio::spawn(async move {
            let cb = format!("{}?state={}&code=c", q["redirect_uri"], q["state"]);
            reqwest::get(cb).await.unwrap();
        });
        Ok(())
    };
    let c = session::sign_in(&server.uri(), &cfg, store.clone(), "Mac", false, open)
        .await
        .unwrap();
    (c, store)
}

async fn revoked_tokens(server: &MockServer) -> Vec<String> {
    server
        .received_requests()
        .await
        .unwrap()
        .iter()
        .filter(|r| r.url.path().ends_with("/revoke"))
        .map(|r| {
            url::form_urlencoded::parse(&r.body)
                .find(|(k, _)| k == "token")
                .map(|(_, v)| v.into_owned())
                .unwrap()
        })
        .collect()
}

#[tokio::test]
async fn sign_in_revokes_the_replaced_session() {
    let server = MockServer::start().await;
    let (c, store) = sign_in_over_old(&server, 200).await;
    assert_eq!(store.get(&server.uri()).unwrap().as_deref(), Some("rt-new"));
    assert_eq!(revoked_tokens(&server).await, vec!["rt-old"]);
    assert!(c.replaced.is_none());
}

#[tokio::test]
async fn failed_revoke_keeps_new_session_and_reports_old_token() {
    let server = MockServer::start().await;
    let (c, store) = sign_in_over_old(&server, 503).await;
    assert!(c.tokens.has_session().await);
    assert_eq!(store.get(&server.uri()).unwrap().as_deref(), Some("rt-new"));
    assert_eq!(c.replaced.as_deref(), Some("rt-old"));
    // Retried like "Sign out while offline".
    assert_eq!(revoked_tokens(&server).await, vec!["rt-old"]);
}

// The first sign-in (nothing stored) revokes nothing.
#[tokio::test]
async fn first_sign_in_revokes_nothing() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt"}),
        ))
        .mount(&server)
        .await;
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let open = move |authorize: String| {
        let u = url::Url::parse(&authorize).unwrap();
        let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
        tokio::spawn(async move {
            reqwest::get(format!("{}?state={}&code=c", q["redirect_uri"], q["state"]))
                .await
                .unwrap();
        });
        Ok(())
    };
    let c = session::sign_in(&server.uri(), &cfg, store, "Mac", false, open)
        .await
        .unwrap();
    assert!(c.replaced.is_none());
    assert!(revoked_tokens(&server).await.is_empty());
}
