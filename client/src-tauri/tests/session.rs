//! L1 tests of the connect / sign-in / sign-out flows against a mock server and Keycloak
//! (tasks 12.3; client halves of 12.9, 12.66, 12.75).

use keyconnect_desktop::config::Why;
use keyconnect_desktop::session::{self, ConnectError, SignInError};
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
    // Each answer says why (easy-first-sign-in D9).
    for (uri, why) in [
        (server.uri(), Why::Error(500)),
        (server.uri(), Why::NotKeyConnect),
        ("http://127.0.0.1:9".into(), Why::NoAnswer),
        ("http://no-such-host.invalid".into(), Why::NotFound),
    ] {
        match session::discover(&uri).await {
            Err(ConnectError::Unusable(w)) => assert_eq!(w, why, "{uri}"),
            _ => panic!("{uri} was accepted"),
        }
    }
}

// A page that is not KeyConnect's (404), and a KeyConnect server reached under another address than its own.
#[tokio::test]
async fn other_websites_and_addresses_say_so() {
    let server = MockServer::start().await;
    let why = |r: Result<session::Discovered, ConnectError>| match r {
        Err(ConnectError::Unusable(w)) => w,
        _ => panic!("accepted"),
    };
    assert_eq!(
        why(session::discover(&server.uri()).await),
        Why::NotKeyConnect
    );
    let mut cfg = config(&server.uri());
    cfg["issuer"] = "https://kc.example.com/auth/realms/keyconnect".into();
    serve_config(&server, cfg).await;
    assert_eq!(
        why(session::discover(&server.uri()).await),
        Why::OtherAddress
    );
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
        "revoke@pending",
        "Ana's MacBook Pro ☕",
        false,
        open,
    )
    .await
    .unwrap();
    assert!(s.conn.tokens.has_session().await);
    // Stored under the pending key the caller passed until the sign-in counts (desktop-remember-servers).
    assert_eq!(store.get("revoke@pending").unwrap().as_deref(), Some("rt"));
    assert_eq!(store.get(&server.uri()).unwrap(), None);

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

// 12.75 (#X447) client half / desktop-remember-servers design 5: a pending revoke fails while the server is down and
// keeps its token; the next try refreshes (rotated token written back first), signs out at the server and forgets.
#[tokio::test]
async fn pending_revoke_retries_until_the_server_is_back() {
    use keyconnect_desktop::settings::PendingRevoke;
    let server = MockServer::start().await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("revoke@r", "rt-off").unwrap();
    let p = PendingRevoke {
        server: server.uri(),
        issuer: format!("{}{ISSUER_PATH}", server.uri()),
        client_id: "kc-desktop".into(),
        since: 0,
    };
    let token = format!("{ISSUER_PATH}/protocol/openid-connect/token");
    Mock::given(method("POST"))
        .and(path(token.clone()))
        .respond_with(ResponseTemplate::new(503))
        .up_to_n_times(1)
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!(
            "{ISSUER_PATH}/protocol/openid-connect/revoke"
        )))
        .respond_with(ResponseTemplate::new(503))
        .mount(&server)
        .await;
    assert!(!session::revoke_pending(&p, store.clone(), "revoke@r").await);
    assert_eq!(store.get("revoke@r").unwrap().as_deref(), Some("rt-off"));

    Mock::given(method("POST"))
        .and(path(token))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt-rotated"}),
        ))
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path("/api/app/signout"))
        .respond_with(ResponseTemplate::new(204))
        .expect(1)
        .mount(&server)
        .await;
    assert!(session::revoke_pending(&p, store.clone(), "revoke@r").await);
    assert_eq!(store.get("revoke@r").unwrap(), None);
}

// design 5: a session already gone (refresh refused) ends the pending revoke.
#[tokio::test]
async fn pending_revoke_of_a_gone_session_is_done() {
    use keyconnect_desktop::settings::PendingRevoke;
    let server = MockServer::start().await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("revoke@r", "rt").unwrap();
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(
            ResponseTemplate::new(400).set_body_json(serde_json::json!({"error": "invalid_grant"})),
        )
        .mount(&server)
        .await;
    let p = PendingRevoke {
        server: server.uri(),
        issuer: format!("{}{ISSUER_PATH}", server.uri()),
        client_id: "kc-desktop".into(),
        since: 0,
    };
    assert!(session::revoke_pending(&p, store.clone(), "revoke@r").await);
    assert_eq!(store.get("revoke@r").unwrap(), None);
}

// design 5 / desktop-client "Token storage": a pending revoke never sends its token to an issuer on another host; it
// takes the server's checked config instead (like a remembered issuer), and waits while the server is unreachable.
#[tokio::test]
async fn pending_revoke_checks_the_issuer() {
    use keyconnect_desktop::settings::PendingRevoke;
    let server = MockServer::start().await;
    let elsewhere = MockServer::start().await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("revoke@r", "rt").unwrap();
    let p = PendingRevoke {
        server: server.uri(),
        issuer: format!("{}{ISSUER_PATH}", elsewhere.uri()),
        client_id: "kc-desktop".into(),
        since: 0,
    };
    // Config unreachable: not done, token kept.
    assert!(!session::revoke_pending(&p, store.clone(), "revoke@r").await);
    assert_eq!(store.get("revoke@r").unwrap().as_deref(), Some("rt"));
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_json(config(&server.uri())))
        .mount(&server)
        .await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(400))
        .mount(&server)
        .await;
    assert!(session::revoke_pending(&p, store.clone(), "revoke@r").await);
    assert_eq!(store.get("revoke@r").unwrap(), None);
    assert!(elsewhere.received_requests().await.unwrap().is_empty());
}

// design 5: a keychain that cannot be read now is not "done": the record stays for a later pass.
#[tokio::test]
async fn pending_revoke_waits_for_an_unreadable_keychain() {
    use keyconnect_desktop::settings::PendingRevoke;
    let p = PendingRevoke {
        server: "https://keyconnect.example.com".into(),
        issuer: "https://keyconnect.example.com/auth/realms/keyconnect".into(),
        client_id: "kc-desktop".into(),
        since: 0,
    };
    assert!(!session::revoke_pending(&p, Arc::new(LockedKeychain), "revoke@r").await);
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
    let out = session::resume(
        &server.uri(),
        &server.uri(),
        pair(&server.uri()),
        stored(&server.uri()),
    )
    .await;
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
        session::resume(&server.uri(), &server.uri(), None, stored(&server.uri())).await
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
    let out = session::resume(server, server, None, store.clone()).await;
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
    let ResumeOutcome::Resumed(r) =
        session::resume(server, server, pair(server), stored(server)).await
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
    let ResumeOutcome::Resumed(r) = session::resume(
        &server.uri(),
        &server.uri(),
        remembered,
        stored(&server.uri()),
    )
    .await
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
    let out = session::resume(server, server, remembered, store.clone()).await;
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
    let ResumeOutcome::Resumed(r) = session::resume(
        &server.uri(),
        &server.uri(),
        pair(&server.uri()),
        stored(&server.uri()),
    )
    .await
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
        let out = session::resume(&server.uri(), &server.uri(), remembered, store.clone()).await;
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
        session::resume(&server.uri(), &server.uri(), None, stored(&server.uri())).await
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
        let out = session::resume(&server.uri(), &server.uri(), remembered, store.clone()).await;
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
    let out = session::resume(
        &server.uri(),
        &server.uri(),
        pair(&server.uri()),
        Arc::new(LockedKeychain),
    )
    .await;
    assert!(matches!(
        out,
        ResumeOutcome::NeedsSignIn {
            keychain_unreadable: true
        }
    ));
    assert!(server.received_requests().await.unwrap().is_empty());
}

/* ---------- desktop-remember-servers: a sign-in counts only with /api/app/me; the caller replaces ---------- */

/// Sign in against `server` (token endpoint returns `rt-new`) with an account's `rt-old` already stored.
async fn sign_in_over_old(
    server: &MockServer,
    me: bool,
) -> (session::SignedIn, Arc<dyn SecretStore>) {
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
    if me {
        Mock::given(method("GET"))
            .and(path("/api/app/me"))
            .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
                "user_id": "u-ben", "name": "Ben Miller", "email": null, "group": null,
                "group_state": "none", "notifications": {}
            })))
            .mount(server)
            .await;
    }
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("refresh@a", "rt-old").unwrap();
    let open = move |authorize: String| {
        let u = url::Url::parse(&authorize).unwrap();
        let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
        tokio::spawn(async move {
            let cb = format!("{}?state={}&code=c", q["redirect_uri"], q["state"]);
            reqwest::get(cb).await.unwrap();
        });
        Ok(())
    };
    let c = session::sign_in(
        &server.uri(),
        &cfg,
        store.clone(),
        "revoke@p",
        "Mac",
        false,
        open,
    )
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

// The sign-in itself stores only under its pending key, answers who signed in, and revokes nothing; moving it to
// the account (`rekey`) writes the account's entry first and deletes the pending one.
#[tokio::test]
async fn sign_in_answers_me_and_touches_only_its_pending_key() {
    let server = MockServer::start().await;
    let (si, store) = sign_in_over_old(&server, true).await;
    let me = si.me.as_ref().unwrap();
    assert_eq!(
        (me.user_id.as_str(), me.name.as_str()),
        ("u-ben", "Ben Miller")
    );
    assert_eq!(store.get("refresh@a").unwrap().as_deref(), Some("rt-old"));
    assert_eq!(store.get("revoke@p").unwrap().as_deref(), Some("rt-new"));
    assert!(revoked_tokens(&server).await.is_empty());
    si.conn.tokens.rekey("refresh@a").await;
    assert_eq!(store.get("refresh@a").unwrap().as_deref(), Some("rt-new"));
    assert_eq!(store.get("revoke@p").unwrap(), None);
}

// `/api/app/me` failing: the sign-in does not count; its token stays under the pending key for the revoker.
#[tokio::test]
async fn sign_in_without_me_does_not_count() {
    let server = MockServer::start().await;
    let (si, store) = sign_in_over_old(&server, false).await;
    assert!(si.me.is_err());
    assert_eq!(store.get("revoke@p").unwrap().as_deref(), Some("rt-new"));
    assert_eq!(store.get("refresh@a").unwrap().as_deref(), Some("rt-old"));
}

/// The browser tab's page for a sign-in whose token endpoint answers `token` and `/api/app/me` answers `me`.
async fn browser_page(
    token: ResponseTemplate,
    me: ResponseTemplate,
    query: &str,
) -> (bool, String) {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(token)
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/me"))
        .respond_with(me)
        .mount(&server)
        .await;
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let mut tab = None;
    let query = query.to_string();
    let r: Result<_, SignInError> = session::sign_in(
        &server.uri(),
        &cfg,
        Arc::new(MemoryStore::default()),
        "revoke@p",
        "Mac",
        false,
        |authorize| {
            let u = url::Url::parse(&authorize).unwrap();
            let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
            let cb = format!("{}?state={}&{query}", q["redirect_uri"], q["state"]);
            tab = Some(tokio::spawn(async move {
                reqwest::get(cb).await.unwrap().text().await.unwrap()
            }));
            Ok(())
        },
    )
    .await;
    (r.is_ok_and(|s| s.me.is_ok()), tab.unwrap().await.unwrap())
}

// easy-first-sign-in D10: the browser says "You're signed in" only when the app is; a failure shows there as well.
#[tokio::test]
async fn the_browser_page_waits_for_the_apps_outcome() {
    let token = || {
        ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt"}),
        )
    };
    let me = || {
        ResponseTemplate::new(200).set_body_json(serde_json::json!({
            "user_id": "u-ben", "name": "Ben", "email": null, "group": null, "group_state": "none", "notifications": {}
        }))
    };
    let (ok, page) = browser_page(token(), me(), "code=c").await;
    assert!(ok && page.contains("You&#39;re signed in") && page.contains("Go back to KeyConnect"));
    let refused =
        ResponseTemplate::new(400).set_body_json(serde_json::json!({"error": "invalid_grant"}));
    for (token, me, query, text) in [
        (
            token(),
            ResponseTemplate::new(500),
            "code=c",
            session::SIGN_IN_FAILED,
        ),
        (
            ResponseTemplate::new(503),
            me(),
            "code=c",
            session::SIGN_IN_FAILED,
        ),
        (refused, me(), "code=c", session::SIGN_IN_REFUSED),
        (
            token(),
            me(),
            "error=access_denied",
            session::SIGN_IN_REFUSED,
        ),
    ] {
        let (ok, page) = browser_page(token, me, query).await;
        assert!(!ok);
        assert!(
            page.contains("Not signed in") && page.contains(text),
            "{page}"
        );
        assert!(!page.contains("You&#39;re signed in"));
    }
}

/// A keychain that reads (empty) but refuses every write, like a locked gnome-keyring whose prompt was ignored.
struct RefusesWrites;
impl SecretStore for RefusesWrites {
    fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
        Ok(None)
    }
    fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
        Err(StoreError("the keychain did not answer".into()))
    }
    fn delete(&self, _: &str) -> Result<(), StoreError> {
        Ok(())
    }
}

// fix-linux-desktop-issues 1.3 / desktop-client "Keychain write fails": the sign-in still finishes, signed in with the
// token in memory only (`remembered` false: the shell shows NOT_REMEMBERED), and becoming an account keeps it so.
#[tokio::test]
async fn a_failed_keychain_write_ends_the_sign_in_memory_only() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at", "expires_in": 300, "refresh_token": "rt"}),
        ))
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/me"))
        .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
            "user_id": "u-nina", "name": "Nina Berg", "email": null, "group": null,
            "group_state": "none", "notifications": {}
        })))
        .mount(&server)
        .await;
    let cfg: keyconnect_desktop::api::PublicConfig =
        serde_json::from_value(config(&server.uri())).unwrap();
    let open = move |authorize: String| {
        let u = url::Url::parse(&authorize).unwrap();
        let q: std::collections::HashMap<_, _> = u.query_pairs().into_owned().collect();
        tokio::spawn(async move {
            let cb = format!("{}?state={}&code=c", q["redirect_uri"], q["state"]);
            reqwest::get(cb).await.unwrap();
        });
        Ok(())
    };
    let si = session::sign_in(
        &server.uri(),
        &cfg,
        Arc::new(RefusesWrites),
        "revoke@p",
        "Laptop",
        false,
        open,
    )
    .await
    .expect("a failed keychain write must not fail the sign-in");
    assert_eq!(si.me.unwrap().user_id, "u-nina");
    assert!(si.conn.tokens.has_session().await);
    assert!(!si.conn.tokens.remembered());
    assert!(!si.conn.tokens.rekey("refresh@a").await);
    assert!(!si.conn.tokens.remembered());
    assert_eq!(si.conn.tokens.refresh_token().await.as_deref(), Some("rt"));
}

// fix-linux-desktop-issues 1.4: revokes left by failed sign-ins (issue #3) are cleared by the start-up pass: one whose
// token never reached the keychain, one whose session the server already ended, one past the 30-day give-up. The
// in-flight sign-in's own revoke is skipped.
#[tokio::test]
async fn start_up_pass_clears_three_stale_revokes() {
    use keyconnect_desktop::settings::PendingRevoke;
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(format!("{ISSUER_PATH}/protocol/openid-connect/token")))
        .respond_with(ResponseTemplate::new(400))
        .mount(&server)
        .await;
    let now = 100 * 24 * 3600;
    let rec = |server: &str, since: i64| PendingRevoke {
        server: server.into(),
        issuer: format!("{server}{ISSUER_PATH}"),
        client_id: "kc-desktop".into(),
        since,
    };
    let pending: std::collections::BTreeMap<String, PendingRevoke> = [
        ("a".to_string(), rec(&server.uri(), now - 60)),
        ("b".to_string(), rec(&server.uri(), now - 60)),
        ("c".to_string(), rec("https://gone.example.com", 0)),
        ("d".to_string(), rec(&server.uri(), now)),
    ]
    .into();
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("revoke@b", "rt-b").unwrap();
    store.set("revoke@c", "rt-c").unwrap();
    store.set("revoke@d", "rt-d").unwrap();
    let skip = ["d".to_string()].into();
    let mut done = session::revoke_pass(&pending, &skip, store.clone(), now).await;
    done.sort();
    assert_eq!(done, ["a", "b", "c"]);
    assert_eq!(store.get("revoke@b").unwrap(), None);
    assert_eq!(store.get("revoke@c").unwrap(), None);
    assert_eq!(store.get("revoke@d").unwrap().as_deref(), Some("rt-d"));
}
