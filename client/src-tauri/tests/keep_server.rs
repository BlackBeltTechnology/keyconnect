//! keep-server-on-sign-in: signing in again keeps the server and settings, a fresh login for another person,
//! and the local server probe (desktop-client "Sign in again keeps the server", "Sign in as someone else",
//! "KeyConnect on this computer").
use keyconnect_desktop::{local, oidc::Oidc, settings::Settings};
use std::time::{Duration, Instant};

// 1.1: onboarding is remembered; Sign out only clears setup_done.
#[test]
fn onboarded_survives_sign_out() {
    let mut s = Settings::default();
    assert!(!s.onboarded && !s.setup_done);
    s.signed_in();
    assert!(s.onboarded && s.setup_done);
    s.signed_out();
    assert!(s.onboarded && !s.setup_done);
}

#[test]
fn installs_that_finished_setup_count_as_onboarded() {
    let dir = std::env::temp_dir().join(format!("kc-keep-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("settings.json");
    std::fs::write(
        &path,
        r#"{"server":"https://kc.localhost:8443","setup_done":true,"theme":"dark"}"#,
    )
    .unwrap();
    let s = Settings::load(&path);
    assert!(s.onboarded && s.setup_done);
    std::fs::write(
        &path,
        r#"{"server":"https://kc.localhost:8443","setup_done":false}"#,
    )
    .unwrap();
    assert!(!Settings::load(&path).onboarded);
    std::fs::write(
        &path,
        r#"{"server":"https://kc.localhost:8443","setup_done":false,"onboarded":true}"#,
    )
    .unwrap();
    assert!(Settings::load(&path).onboarded);
    let _ = std::fs::remove_dir_all(dir);
}

// Quitting before the first sign-in finishes keeps the typed address for the next start; it is no server yet.
#[test]
fn typed_address_survives_a_restart() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    let s = Settings {
        typed: Some("https://kc.example.com".into()),
        ..Default::default()
    };
    s.save(&path).unwrap();
    let mut s = Settings::load(&path);
    assert_eq!(s.typed.as_deref(), Some("https://kc.example.com"));
    assert!(s.server.is_none() && s.used_servers.is_empty() && !s.onboarded);
    s.upsert_account(
        "https://b.example",
        "i",
        "c",
        "u",
        "Nora",
        None,
        1,
        &mut || "a".into(),
    );
    assert_eq!(s.typed, None); // a sign-in counted
}

// 1.2: "Sign in as someone else" asks Keycloak for a fresh login; a normal sign-in does not.
#[test]
fn fresh_sign_in_sends_prompt_login() {
    let o = Oidc::new(
        "https://kc.localhost:8443/auth/realms/keyconnect",
        "kc-desktop",
    );
    let plain =
        url::Url::parse(&o.authorize_url("http://127.0.0.1:1/callback", "S", "C", false)).unwrap();
    let fresh =
        url::Url::parse(&o.authorize_url("http://127.0.0.1:1/callback", "S", "C", true)).unwrap();
    assert!(plain.query_pairs().all(|(k, _)| k != "prompt"));
    assert_eq!(
        fresh
            .query_pairs()
            .find(|(k, _)| k == "prompt")
            .map(|(_, v)| v.into_owned())
            .as_deref(),
        Some("login")
    );
    let rest = |u: &url::Url| {
        u.query_pairs()
            .filter(|(k, _)| k != "prompt")
            .map(|(k, v)| format!("{k}={v}"))
            .collect::<Vec<_>>()
    };
    assert_eq!(rest(&plain), rest(&fresh));
}

fn config(issuer: &str) -> Vec<u8> {
    serde_json::to_vec(&serde_json::json!({"issuer": issuer, "web_client_id": "kc-web", "desktop_client_id": "kc-desktop",
        "api_version": "1.0", "min_app_version": "0.0.0", "features": [], "update_manifest_url": "https://kc.localhost:8443/updates/latest.json"}))
    .unwrap()
}

// 1.4: only a KeyConnect config for the fixed origin is offered.
#[test]
fn probe_decision() {
    assert_eq!(local::ORIGIN, "https://kc.localhost:8443");
    let ok = config("https://kc.localhost:8443/auth/realms/keyconnect");
    assert_eq!(
        local::decide(200, &ok).as_deref(),
        Some("https://kc.localhost:8443")
    );
    assert_eq!(
        local::decide(
            200,
            &config("https://login.other.example/auth/realms/keyconnect")
        ),
        None
    );
    assert_eq!(
        local::decide(200, &config("https://kc.localhost/auth/realms/keyconnect")),
        None
    ); // other port
    assert_eq!(local::decide(200, b"<html>not KeyConnect</html>"), None);
    assert_eq!(local::decide(302, &ok), None);
    assert_eq!(local::decide(500, &ok), None);
}

// 1.4: nothing listening -> no suggestion, within the 2 s budget.
#[tokio::test]
async fn probe_gives_up_quickly() {
    let t = Instant::now();
    assert_eq!(local::probe_at("https://kc.localhost:1").await, None);
    assert!(
        t.elapsed() < Duration::from_millis(2500),
        "{:?}",
        t.elapsed()
    );
}

// 1.5: a body over the cap is never parsed (a hostile local service cannot make the app buffer much).
#[test]
fn probe_body_is_capped() {
    let ok = config("https://kc.localhost:8443/auth/realms/keyconnect");
    let mut big = ok.clone();
    big.extend(std::iter::repeat_n(b' ', local::MAX_BODY));
    assert!(local::within_cap(ok.len()));
    assert!(!local::within_cap(big.len()));
}
