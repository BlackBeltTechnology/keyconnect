//! L1 tests of the generated API client against a mock keyconnect-api / Keycloak (tasks 12.2, 12.3, 12.51, 10.57).

use keyconnect_desktop::api::{Api, ApiError, SharingSettings};
use keyconnect_desktop::oidc::{Oidc, TokenResponse};
use keyconnect_desktop::tokens::{MemoryStore, Tokens};
use std::sync::Arc;
use std::time::Duration;
use wiremock::matchers::{body_string_contains, header, method, path};
use wiremock::{Mock, MockServer, Request, ResponseTemplate};

fn token_body(access: &str) -> serde_json::Value {
    serde_json::json!({"access_token": access, "expires_in": 300, "refresh_token": "rt-2", "token_type": "Bearer"})
}

async fn signed_in(server: &MockServer, access: &str, expires_in: i64) -> Arc<Tokens> {
    let oidc = Oidc::new(
        &format!("{}/auth/realms/keyconnect", server.uri()),
        "kc-desktop",
    );
    let tokens = Arc::new(Tokens::new(oidc, Arc::new(MemoryStore::default()), "srv"));
    tokens
        .signed_in(TokenResponse {
            access_token: access.into(),
            expires_in,
            refresh_token: Some("rt-1".into()),
        })
        .await;
    tokens
}

fn account_json() -> serde_json::Value {
    serde_json::json!([{
        "id": "6f1c5a1e-0000-4000-8000-000000000001", "label": "Claude Max", "provider": "anthropic", "provider_name": "Claude",
        "plan": "subscription_window", "status": "active", "paused_by": null,
        "windows": [{"window": "5h", "used_pct": 35.0, "reset_at": null, "known": true}],
        "left_pct": 65.0, "sharing_enabled": true, "limit_pct": 60, "leftovers_enabled": false,
        "limit_min_pct": 10, "limit_max_pct": 80, "weekly_budget_usd": null, "gifts_given": [],
        "provider_name": "Claude", "plan_name": "Max 5x", "fee_usd": "100.00", "fee_by_owner": false,
        "provider_email": null
    }])
}

// Scenario "Bearer token on API calls" + "Version header" (12.3, F28).
#[tokio::test]
async fn app_calls_carry_bearer_and_version_header_and_no_cookie() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/app/accounts"))
        .and(header("authorization", "Bearer at-1"))
        .and(header("x-keyconnect-app", env!("CARGO_PKG_VERSION")))
        .respond_with(ResponseTemplate::new(200).set_body_json(account_json()))
        .expect(1)
        .mount(&server)
        .await;
    let api = Api::new(&server.uri(), Some(signed_in(&server, "at-1", 300).await));
    let accounts = api.accounts().await.unwrap();
    assert_eq!(accounts[0].label, "Claude Max");
    assert_eq!(accounts[0].limit_pct, Some(60));
    let reqs = server.received_requests().await.unwrap();
    assert!(reqs
        .iter()
        .all(|r| !r.headers.contains_key("cookie") && !r.headers.contains_key("x-csrf-token")));
}

// Routes still answer 501 in wave 2: the error envelope is surfaced, not a panic.
#[tokio::test]
async fn error_envelope_is_decoded() {
    let server = MockServer::start().await;
    Mock::given(method("PUT"))
        .and(path("/api/app/accounts/a1/sharing"))
        .respond_with(ResponseTemplate::new(501).set_body_json(serde_json::json!(
            {"error": {"type": "keyconnect_not_implemented", "message": "Not implemented yet", "code": 501}})))
        .mount(&server)
        .await;
    let api = Api::new(&server.uri(), Some(signed_in(&server, "at-1", 300).await));
    let body = SharingSettings {
        sharing_enabled: Some(true),
        limit_pct: Some(70),
        leftovers_enabled: Some(false),
    };
    match api.set_sharing("a1", &body).await {
        Err(ApiError::Http {
            status: 501,
            detail: Some(d),
        }) => assert_eq!(d.type_, "keyconnect_not_implemented"),
        other => panic!("unexpected {other:?}"),
    }
}

// Public config is read without a token (desktop-client "Config read on connect").
#[tokio::test]
async fn public_config_without_token() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/public/config"))
        .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({
            "issuer": "x", "web_client_id": "kc-web", "desktop_client_id": "kc-desktop", "api_version": "1.0",
            "min_app_version": "0.0.0", "features": ["asks"], "update_manifest_url": "u"})))
        .mount(&server)
        .await;
    let api = Api::new(&server.uri(), Some(signed_in(&server, "at-1", 300).await));
    assert_eq!(
        api.public_config().await.unwrap().desktop_client_id,
        "kc-desktop"
    );
    let reqs = server.received_requests().await.unwrap();
    assert!(!reqs[0].headers.contains_key("authorization"));
}

// HTTP 426 (or below minAppVersion): must update, and no further /api/app/* call (12.38 client half).
#[tokio::test]
async fn http_426_blocks_further_app_calls() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/app/me"))
        .respond_with(ResponseTemplate::new(426))
        .expect(1)
        .mount(&server)
        .await;
    let api = Api::new(&server.uri(), Some(signed_in(&server, "at-1", 300).await));
    assert!(matches!(api.me().await, Err(ApiError::MustUpdate)));
    assert!(matches!(api.accounts().await, Err(ApiError::MustUpdate)));
    assert_eq!(server.received_requests().await.unwrap().len(), 1);
}

// 12.51 (#P403): 20 concurrent calls at access token expiry, refresh delayed 2 s: exactly 1 refresh,
// 20 of 20 calls use the new token.
#[tokio::test]
async fn refresh_is_single_flight() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(
            "/auth/realms/keyconnect/protocol/openid-connect/token",
        ))
        .and(body_string_contains("grant_type=refresh_token"))
        .and(body_string_contains("refresh_token=rt-1"))
        .respond_with(
            ResponseTemplate::new(200)
                .set_body_json(token_body("at-new"))
                .set_delay(Duration::from_secs(2)),
        )
        .expect(1)
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/queue"))
        .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({"items": []})))
        .mount(&server)
        .await;
    let api = Arc::new(Api::new(
        &server.uri(),
        Some(signed_in(&server, "at-old", 0).await),
    ));
    let calls: Vec<_> = (0..20)
        .map(|_| {
            let api = api.clone();
            tokio::spawn(async move { api.queue().await })
        })
        .collect();
    for c in calls {
        c.await.unwrap().unwrap();
    }
    let reqs = server.received_requests().await.unwrap();
    let app: Vec<&Request> = reqs
        .iter()
        .filter(|r| r.url.path() == "/api/app/queue")
        .collect();
    assert_eq!(app.len(), 20);
    assert!(app
        .iter()
        .all(|r| r.headers.get("authorization").unwrap() == "Bearer at-new"));
    assert_eq!(
        reqs.iter()
            .filter(|r| r.url.path().ends_with("/token"))
            .count(),
        1
    );
}

// 10.57 (#P310): 10 concurrent `/api/app/*` calls at expiry, 100 iterations (a fresh expiry each): exactly 1 refresh
// per expiry, 10 of 10 calls succeed with the new token.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn refresh_single_flight_100_iterations() {
    for i in 0..100 {
        let server = MockServer::start().await;
        let fresh = format!("at-new-{i}");
        Mock::given(method("POST"))
            .and(path(
                "/auth/realms/keyconnect/protocol/openid-connect/token",
            ))
            .and(body_string_contains("grant_type=refresh_token"))
            .respond_with(
                ResponseTemplate::new(200)
                    .set_body_json(token_body(&fresh))
                    .set_delay(Duration::from_millis(50)),
            )
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/api/app/queue"))
            .respond_with(
                ResponseTemplate::new(200).set_body_json(serde_json::json!({"items": []})),
            )
            .mount(&server)
            .await;
        let api = Arc::new(Api::new(
            &server.uri(),
            Some(signed_in(&server, "at-old", 0).await),
        ));
        let calls: Vec<_> = (0..10)
            .map(|_| {
                let api = api.clone();
                tokio::spawn(async move { api.queue().await })
            })
            .collect();
        for c in calls {
            c.await.unwrap().unwrap();
        }
        let reqs = server.received_requests().await.unwrap();
        let refreshes = reqs
            .iter()
            .filter(|r| r.url.path().ends_with("/token"))
            .count();
        assert_eq!(refreshes, 1, "iteration {i}");
        let bearer = format!("Bearer {fresh}");
        let app: Vec<&Request> = reqs
            .iter()
            .filter(|r| r.url.path() == "/api/app/queue")
            .collect();
        assert_eq!(app.len(), 10, "iteration {i}");
        assert!(
            app.iter()
                .all(|r| r.headers.get("authorization").unwrap() == bearer.as_str()),
            "iteration {i}"
        );
    }
}

// A refused refresh (rotated token replay, revoked session) signs the app out (12.67 client half).
#[tokio::test]
async fn refused_refresh_signs_out() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path(
            "/auth/realms/keyconnect/protocol/openid-connect/token",
        ))
        .respond_with(
            ResponseTemplate::new(400).set_body_json(serde_json::json!({"error": "invalid_grant"})),
        )
        .mount(&server)
        .await;
    let tokens = signed_in(&server, "at-old", 0).await;
    let api = Api::new(&server.uri(), Some(tokens.clone()));
    assert!(matches!(api.queue().await, Err(ApiError::SignedOut)));
    assert!(!tokens.has_session().await);
}
