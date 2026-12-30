//! L1 never-sign-users-out: the app forgets a session only on Keycloak's `invalid_grant`; a server 401 renews the
//! token once; the access token is checked against the wall clock too (sleep); keep-alive and retry timing rules.

use keyconnect_desktop::api::{Api, ApiError};
use keyconnect_desktop::oidc::{Oidc, OidcError, TokenResponse};
use keyconnect_desktop::tokens::{access_fresh, MemoryStore, SecretStore, Tokens};
use std::sync::Arc;
use std::time::{Duration, SystemTime};
use wiremock::matchers::{header, method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const ISSUER_PATH: &str = "/auth/realms/keyconnect";
const TOKEN: &str = "/auth/realms/keyconnect/protocol/openid-connect/token";

fn oidc(server: &MockServer) -> Oidc {
    Oidc::new(&format!("{}{ISSUER_PATH}", server.uri()), "kc-desktop")
}

fn new_pair() -> serde_json::Value {
    serde_json::json!({"access_token": "at2", "expires_in": 300, "refresh_token": "rt2"})
}

async fn token_answers(
    server: &MockServer,
    status: u16,
    body: Option<serde_json::Value>,
    raw: Option<&str>,
) {
    let mut r = ResponseTemplate::new(status);
    if let Some(b) = body {
        r = r.set_body_json(b);
    }
    if let Some(s) = raw {
        r = r.set_body_string(s);
    }
    Mock::given(method("POST"))
        .and(path(TOKEN))
        .respond_with(r)
        .mount(server)
        .await;
}

async fn token_calls(server: &MockServer) -> usize {
    server
        .received_requests()
        .await
        .unwrap_or_default()
        .iter()
        .filter(|r| r.url.path() == TOKEN)
        .count()
}

async fn signed_in(server: &MockServer, store: Arc<dyn SecretStore>) -> Arc<Tokens> {
    store.set("k", "rt").unwrap();
    let t = Arc::new(Tokens::new(oidc(server), store, "k"));
    t.signed_in(TokenResponse {
        access_token: "at1".into(),
        expires_in: 300,
        refresh_token: Some("rt".into()),
    })
    .await;
    t
}

// desktop-client "When the app asks to sign in again": only `invalid_grant` is "session gone".
#[tokio::test]
async fn only_invalid_grant_is_a_refusal() {
    let cases: [(u16, Option<serde_json::Value>, Option<&str>, bool); 6] = [
        (
            400,
            Some(serde_json::json!({"error": "invalid_grant"})),
            None,
            true,
        ),
        (
            401,
            Some(serde_json::json!({"error": "invalid_grant"})),
            None,
            true,
        ),
        (
            400,
            Some(serde_json::json!({"error": "invalid_client"})),
            None,
            false,
        ),
        (
            401,
            Some(serde_json::json!({"error": "unauthorized_client"})),
            None,
            false,
        ),
        (401, None, Some("<html>proxy login</html>"), false),
        (503, None, Some("down"), false),
    ];
    for (status, body, raw, refused) in cases {
        let server = MockServer::start().await;
        token_answers(&server, status, body.clone(), raw).await;
        let got = oidc(&server).refresh("rt").await;
        assert_eq!(
            matches!(got, Err(OidcError::Refused)),
            refused,
            "{status} {body:?} {raw:?}: {got:?}"
        );
    }
}

#[tokio::test]
async fn transient_keycloak_error_keeps_the_stored_session() {
    let server = MockServer::start().await;
    token_answers(
        &server,
        400,
        Some(serde_json::json!({"error": "invalid_client"})),
        None,
    )
    .await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    store.set("k", "rt").unwrap();
    let t = Tokens::new(oidc(&server), store.clone(), "k");
    assert!(matches!(t.access_token().await, Err(ApiError::Network(_))));
    assert_eq!(store.get("k").unwrap().as_deref(), Some("rt"));
    assert!(t.has_session().await);
}

// D3: the monotonic clock stops while the computer sleeps; the wall clock decides too.
#[test]
fn access_token_needs_both_clocks() {
    let mono_now = tokio::time::Instant::now();
    let wall_now = SystemTime::now();
    let ahead = Duration::from_secs(240);
    assert!(access_fresh(
        mono_now + ahead,
        wall_now + ahead,
        mono_now,
        wall_now
    ));
    // Woke after 8 h: monotonic deadline still 4 min ahead, wall-clock deadline long past.
    assert!(!access_fresh(
        mono_now + ahead,
        wall_now - Duration::from_secs(8 * 3600),
        mono_now,
        wall_now
    ));
    assert!(!access_fresh(
        mono_now + Duration::from_secs(10),
        wall_now + ahead,
        mono_now,
        wall_now
    ));
}

async fn me_answers(server: &MockServer, bearer: &str, status: u16) {
    Mock::given(method("GET"))
        .and(path("/api/app/me"))
        .and(header("authorization", format!("Bearer {bearer}").as_str()))
        .respond_with(ResponseTemplate::new(status).set_body_json(serde_json::json!({})))
        .mount(server)
        .await;
}

// D2: a server 401 renews once and repeats the request.
#[tokio::test]
async fn server_401_renews_and_repeats() {
    let server = MockServer::start().await;
    token_answers(&server, 200, Some(new_pair()), None).await;
    me_answers(&server, "at1", 401).await;
    me_answers(&server, "at2", 200).await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let api = Api::new(&server.uri(), Some(signed_in(&server, store.clone()).await));
    let me = api.proxy("GET", "/api/app/me", None).await;
    assert!(me.is_ok(), "{me:?}");
    assert_eq!(token_calls(&server).await, 1);
    assert_eq!(store.get("k").unwrap().as_deref(), Some("rt2"));
}

#[tokio::test]
async fn server_401_with_a_gone_session_signs_out() {
    let server = MockServer::start().await;
    token_answers(
        &server,
        400,
        Some(serde_json::json!({"error": "invalid_grant"})),
        None,
    )
    .await;
    me_answers(&server, "at1", 401).await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let api = Api::new(&server.uri(), Some(signed_in(&server, store.clone()).await));
    assert!(matches!(
        api.proxy("GET", "/api/app/me", None).await,
        Err(ApiError::SignedOut)
    ));
    assert_eq!(store.get("k").unwrap(), None);
}

#[tokio::test]
async fn repeated_401_with_a_live_session_is_transient() {
    let server = MockServer::start().await;
    token_answers(&server, 200, Some(new_pair()), None).await;
    me_answers(&server, "at1", 401).await;
    me_answers(&server, "at2", 401).await;
    let store: Arc<dyn SecretStore> = Arc::new(MemoryStore::default());
    let api = Api::new(&server.uri(), Some(signed_in(&server, store.clone()).await));
    assert!(matches!(
        api.proxy("GET", "/api/app/me", None).await,
        Err(ApiError::Network(_))
    ));
    assert_eq!(store.get("k").unwrap().as_deref(), Some("rt2"));
    let revokes = server
        .received_requests()
        .await
        .unwrap_or_default()
        .iter()
        .filter(|r| r.url.path().ends_with("/revoke"))
        .count();
    assert_eq!(revokes, 0);
}

#[tokio::test]
async fn burst_of_401s_costs_one_refresh() {
    let server = MockServer::start().await;
    token_answers(&server, 200, Some(new_pair()), None).await;
    let t = signed_in(&server, Arc::new(MemoryStore::default())).await;
    let (a, b, c) = tokio::join!(t.renew("at1"), t.renew("at1"), t.renew("at1"));
    assert_eq!([a.unwrap(), b.unwrap(), c.unwrap()], ["at2", "at2", "at2"]);
    assert_eq!(token_calls(&server).await, 1);
}

// D4: keep-alive refreshes even with a valid access token.
#[tokio::test]
async fn refresh_now_refreshes_a_valid_session() {
    let server = MockServer::start().await;
    token_answers(&server, 200, Some(new_pair()), None).await;
    let t = signed_in(&server, Arc::new(MemoryStore::default())).await;
    t.refresh_now().await.unwrap();
    assert_eq!(token_calls(&server).await, 1);
    assert_eq!(t.access_token().await.unwrap(), "at2");
}

// D4 / D6 timing rules.
#[test]
fn keepalive_due_every_twelve_hours() {
    use keyconnect_desktop::keepalive::{due, EVERY};
    let now = SystemTime::now();
    assert_eq!(EVERY, Duration::from_secs(12 * 3600));
    assert!(due(None, now));
    assert!(!due(Some(now - Duration::from_secs(11 * 3600)), now));
    assert!(due(Some(now - EVERY), now));
    // A wall clock set back keeps the next refresh at most one interval away.
    assert!(due(Some(now + Duration::from_secs(13 * 3600)), now));
}

#[test]
fn start_retry_backs_off_to_five_minutes() {
    use keyconnect_desktop::keepalive::retry_delay;
    let s: Vec<u64> = (0..9).map(|n| retry_delay(n).as_secs()).collect();
    assert_eq!(s, [5, 10, 20, 40, 80, 160, 300, 300, 300]);
}

// easy-first-sign-in D12: a panel that keeps losing its web process is not reloaded for ever; a later loss is.
#[test]
fn the_panel_reloads_three_times_a_minute_at_most() {
    use keyconnect_desktop::keepalive::may_reload;
    let (t0, mut past) = (std::time::Instant::now(), Vec::new());
    let mut at = |s: u64| may_reload(&mut past, t0 + std::time::Duration::from_secs(s));
    assert_eq!([at(0), at(1), at(2), at(3)], [true, true, true, false]);
    assert!(!at(59));
    assert!(at(61));
}
