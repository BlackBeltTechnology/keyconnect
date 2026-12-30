//! L1 tests for live events, loopback listener, device label and token storage
//! (tasks 12.12, 12.30/12.49 listener half, 12.42 label rules, 12.43/12.52/12.68 client half, 10.31, 10.68).

use keyconnect_desktop::events::{self, Footer, Link, Out, SseParser, Timing};
use keyconnect_desktop::{device, loopback, settings};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::time::Instant;

async fn get(addr: &str, target: &str) -> String {
    let mut s = tokio::net::TcpStream::connect(addr).await.unwrap();
    s.write_all(format!("GET {target} HTTP/1.1\r\nHost: localhost\r\n\r\n").as_bytes())
        .await
        .unwrap();
    let mut buf = String::new();
    s.read_to_string(&mut buf).await.unwrap();
    buf
}

async fn wait(lb: loopback::Loopback, path: String, state: String) -> String {
    let (url, held) = lb.wait_held(path, state).await;
    held.answer(&loopback::Page::SignedIn).await;
    url
}

// 10.31 (#E388) + 12.30 (#E471) listener half: only path + state complete; others get 404 and are not returned.
#[tokio::test]
async fn loopback_accepts_only_expected_path_and_state() {
    let lb = loopback::bind(0).await.unwrap();
    let port = lb.port();
    let waiter = tokio::spawn(wait(lb, "/callback".into(), "S".into()));
    assert!(
        get(&format!("127.0.0.1:{port}"), "/callbackx?state=S&code=c")
            .await
            .starts_with("HTTP/1.1 404")
    );
    assert!(
        get(&format!("127.0.0.1:{port}"), "/callback?state=S2&code=c")
            .await
            .starts_with("HTTP/1.1 404")
    );
    assert!(get(&format!("127.0.0.1:{port}"), "/other?state=S")
        .await
        .starts_with("HTTP/1.1 404"));
    assert!(!waiter.is_finished());
    // Browser resolving localhost to IPv6 reaches the ::1 socket.
    assert!(get(&format!("[::1]:{port}"), "/callback?state=S&code=c")
        .await
        .starts_with("HTTP/1.1 200"));
    let url = waiter.await.unwrap();
    assert_eq!(
        url,
        format!("http://localhost:{port}/callback?state=S&code=c")
    );
}

// 12.56 (#F411) listener half: after Cancel (the wait is dropped) the late redirect gets 404, not a dead port.
#[tokio::test]
async fn cancelled_wait_answers_late_redirect_with_404() {
    let lb = loopback::bind(0).await.unwrap().late_404();
    let port = lb.port();
    let waiter = tokio::spawn(wait(lb, "/callback".into(), "S".into()));
    tokio::task::yield_now().await;
    waiter.abort();
    let _ = waiter.await;
    assert!(
        get(&format!("127.0.0.1:{port}"), "/callback?state=S&code=c")
            .await
            .starts_with("HTTP/1.1 404")
    );
    // Provider logins (fixed port) do not linger: a retry binds the port again at once.
    let lb = loopback::bind(0).await.unwrap();
    let port = lb.port();
    let waiter = tokio::spawn(wait(lb, "/cb".into(), "S".into()));
    tokio::task::yield_now().await;
    waiter.abort();
    let _ = waiter.await;
    assert!(loopback::bind(port).await.is_ok());
}

// 12.49 (#E4010) listener half: busy on 127.0.0.1 only or on ::1 only means "Port N is in use".
#[tokio::test]
async fn loopback_port_busy_on_either_family() {
    let v4 = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = v4.local_addr().unwrap().port();
    let err = loopback::bind(port).await.err().unwrap();
    assert_eq!(
        err.to_string(),
        format!("Port {port} is in use by another program")
    );
    drop(v4);
    let v6 = std::net::TcpListener::bind("[::1]:0").unwrap();
    let port = v6.local_addr().unwrap().port();
    assert!(loopback::bind(port).await.is_err());
    drop(v6);
    // Free on both: binds both families on the same port, nothing else.
    let lb = loopback::bind(port).await.unwrap();
    assert_eq!(
        lb.local_addrs(),
        vec![format!("127.0.0.1:{port}"), format!("[::1]:{port}")]
    );
}

// 12.42 (#E4003) / 12.11 label rules: 1..64 chars, empty falls back to the OS name, exact text kept.
#[test]
fn device_label_rules() {
    assert_eq!(device::effective_label(None, "work-laptop"), "work-laptop");
    assert_eq!(
        device::effective_label(Some(""), "work-laptop"),
        "work-laptop"
    );
    assert_eq!(device::effective_label(Some("d"), "work-laptop"), "d");
    let l64 = "é".repeat(64);
    assert!(device::validate_label(&l64).is_ok());
    assert!(device::validate_label(&"é".repeat(65)).is_err());
    assert!(
        device::validate_label("").is_ok(),
        "empty is allowed and falls back"
    );
    assert_eq!(
        device::effective_label(None, "Ana's MacBook Pro ☕"),
        "Ana's MacBook Pro ☕"
    );
    // An OS name over 64 chars is cut to 64 characters, not bytes.
    assert_eq!(
        device::effective_label(None, &"☕".repeat(70))
            .chars()
            .count(),
        64
    );
}

#[test]
fn sse_parser_handles_chunks_comments_and_ids() {
    let mut p = SseParser::default();
    let mut got = p.push(b": heartbeat\n\nid: 41\nevent: ask.rec");
    assert!(got.is_empty());
    got.extend(
        p.push(b"eived\ndata: {\"ask_id\":\"a\"}\n\nid: 42\r\nevent: resync\r\ndata: {}\r\n\r\n"),
    );
    assert_eq!(got.len(), 2);
    assert_eq!((got[0].id, got[0].type_.as_str()), (41, "ask.received"));
    assert_eq!(got[0].data["ask_id"], "a");
    assert_eq!((got[1].id, got[1].type_.as_str()), (42, "resync"));
}

// 12.43 (#E4004) client half + fix-desktop-reconnecting: the footer follows the last contact with the server (stream
// open/data or a successful poll): "Connected" within 60 s, "Reconnecting…" after 60 s without any.
// 12.52 (#P404): stream down for 10 min polls every 60 s (10 or 11 polls); no polls while the stream is up.
#[test]
fn link_footer_and_polling_rules() {
    let t = Timing::default();
    let s = Duration::from_secs;
    let t0 = Instant::now();
    let mut l = Link::new(40, t);
    l.on_open(t0);
    assert_eq!(l.footer(t0), Footer::Connected);
    assert_eq!(l.due(t0 + s(30)), events::Due::default());
    l.on_data(t0 + s(30));
    assert_eq!(l.footer(t0 + s(89)), Footer::Connected);
    assert_eq!(l.footer(t0 + s(91)), Footer::Reconnecting);

    // Stream down, polls succeed: Connected the whole time.
    let mut l = Link::new(40, t);
    l.on_lost(t0);
    let mut polls = 0;
    for sec in 0..=600 {
        let now = t0 + s(sec);
        if l.due(now).poll {
            polls += 1;
            l.on_poll(now, true);
        }
        assert_eq!(l.footer(now), Footer::Connected, "at {sec} s");
    }
    assert!((10..=11).contains(&polls), "{polls}");
    l.on_open(t0 + s(601));
    assert!(!l.due(t0 + s(680)).poll);

    // Polls fail too: Connected until 60 s after the last contact, then Reconnecting…. Signed out wins.
    let mut l = Link::new(0, t);
    l.on_open(t0);
    l.on_lost(t0 + s(1));
    l.on_poll(t0 + s(1), false);
    assert_eq!(l.footer(t0 + s(60)), Footer::Connected);
    assert_eq!(l.footer(t0 + s(61)), Footer::Reconnecting);
    l.signed_out();
    assert_eq!(l.footer(t0 + s(61)), Footer::SignedOut);
    assert_eq!(
        events::footer_text(Footer::Reconnecting, "keyconnect.example.com"),
        "Reconnecting… · keyconnect.example.com"
    );
    assert_eq!(
        events::footer_text(Footer::Connected, "keyconnect.example.com"),
        "Connected · keyconnect.example.com"
    );
    assert_eq!(
        events::footer_text(Footer::SignedOut, "keyconnect.example.com"),
        "Signed out"
    );

    // Dedupe: each id processed once, in order.
    let mut l = Link::new(50, t);
    assert!(!l.accept(50));
    assert!(l.accept(51) && !l.accept(51) && l.accept(52));
    assert_eq!(l.last_id(), 52);
}

// fix-desktop-reconnecting 3.1: quiet reconnect with backoff: 1 s after a drop, doubling for each stream that ended
// within 60 s of opening, at most 60 s; a stream that stayed open 60 s resets it.
#[test]
fn link_reconnect_backoff() {
    let t = Timing::default();
    let s = Duration::from_secs;
    let t0 = Instant::now();
    let mut l = Link::new(0, t);
    let mut now = t0;
    let mut waits = vec![];
    for _ in 0..9 {
        l.on_open(now);
        l.on_lost(now);
        let mut w = 0;
        while !l.due(now + s(w)).reconnect {
            w += 1;
        }
        waits.push(w);
        now += s(w);
    }
    assert_eq!(waits, [1, 2, 4, 8, 16, 32, 60, 60, 60]);
    l.on_open(now);
    l.on_lost(now + s(60));
    assert!(!l.due(now + s(60)).reconnect && l.due(now + s(61)).reconnect);
}
// 12.68 (#X408) client half: stream drops after event 50, polling delivers 51-53, the stream resumes with
// Last-Event-ID 53; every event processed exactly once.
#[tokio::test]
async fn stream_then_poll_then_resume_processes_each_event_once() {
    use wiremock::matchers::{header, method, path, query_param};
    use wiremock::{Mock, MockServer, ResponseTemplate};
    let server = MockServer::start().await;
    let sse = |ids: &[i64]| {
        ids.iter()
            .map(|i| format!("id: {i}\nevent: ask.received\ndata: {{}}\n\n"))
            .collect::<String>()
    };
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .and(header("accept", "text/event-stream"))
        .and(header("last-event-id", "49"))
        .respond_with(
            ResponseTemplate::new(200)
                .insert_header("content-type", "text/event-stream")
                .set_body_string(sse(&[50])),
        )
        .up_to_n_times(1)
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .and(header("accept", "text/event-stream"))
        .and(header("last-event-id", "50"))
        .respond_with(ResponseTemplate::new(502))
        .up_to_n_times(1)
        .mount(&server)
        .await;
    Mock::given(method("GET")).and(path("/api/app/events")).and(query_param("since", "50"))
        .respond_with(ResponseTemplate::new(200).set_body_json(serde_json::json!({"resync": false, "events": [
            {"id": 51, "type": "ask.received", "data": {}}, {"id": 52, "type": "ask.received", "data": {}}, {"id": 53, "type": "gift.ended", "data": {}}]})))
        .mount(&server).await;
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .and(header("accept", "text/event-stream"))
        .and(header("last-event-id", "53"))
        .respond_with(
            ResponseTemplate::new(200)
                .insert_header("content-type", "text/event-stream")
                .set_body_string(sse(&[51, 52, 53, 54])),
        )
        .mount(&server)
        .await;

    let tokens = std::sync::Arc::new(keyconnect_desktop::tokens::Tokens::new(
        keyconnect_desktop::oidc::Oidc::new(
            &format!("{}/auth/realms/k", server.uri()),
            "kc-desktop",
        ),
        std::sync::Arc::new(keyconnect_desktop::tokens::MemoryStore::default()),
        "k",
    ));
    tokens
        .signed_in(keyconnect_desktop::oidc::TokenResponse {
            access_token: "at".into(),
            expires_in: 300,
            refresh_token: Some("rt".into()),
        })
        .await;
    let api = std::sync::Arc::new(keyconnect_desktop::api::Api::new(
        &server.uri(),
        Some(tokens),
    ));
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let timing = Timing {
        silence: Duration::from_millis(300),
        poll: Duration::from_millis(100),
        tick: Duration::from_millis(20),
        retry_min: Duration::from_millis(20),
    };
    let task = tokio::spawn(events::run(api, 49, timing, tx));
    let mut ids = vec![];
    let deadline = Instant::now() + Duration::from_secs(5);
    while ids.last() != Some(&54) && Instant::now() < deadline {
        if let Ok(Some(Out::Event(e))) =
            tokio::time::timeout(Duration::from_millis(200), rx.recv()).await
        {
            ids.push(e.id);
        }
    }
    task.abort();
    assert_eq!(ids, [50, 51, 52, 53, 54]);
}

async fn run_against(
    server: &wiremock::MockServer,
    last_id: i64,
) -> (
    tokio::task::JoinHandle<()>,
    tokio::sync::mpsc::UnboundedReceiver<Out>,
) {
    let tokens = std::sync::Arc::new(keyconnect_desktop::tokens::Tokens::new(
        keyconnect_desktop::oidc::Oidc::new(
            &format!("{}/auth/realms/k", server.uri()),
            "kc-desktop",
        ),
        std::sync::Arc::new(keyconnect_desktop::tokens::MemoryStore::default()),
        "k",
    ));
    tokens
        .signed_in(keyconnect_desktop::oidc::TokenResponse {
            access_token: "at".into(),
            expires_in: 300,
            refresh_token: Some("rt".into()),
        })
        .await;
    let api = std::sync::Arc::new(keyconnect_desktop::api::Api::new(
        &server.uri(),
        Some(tokens),
    ));
    let (tx, rx) = tokio::sync::mpsc::unbounded_channel();
    let timing = Timing {
        silence: Duration::from_millis(300),
        poll: Duration::from_millis(100),
        tick: Duration::from_millis(20),
        retry_min: Duration::from_millis(20),
    };
    (tokio::spawn(events::run(api, last_id, timing, tx)), rx)
}

async fn next_kinds(rx: &mut tokio::sync::mpsc::UnboundedReceiver<Out>, n: usize) -> Vec<String> {
    let mut out = vec![];
    let deadline = Instant::now() + Duration::from_secs(5);
    while out.len() < n && Instant::now() < deadline {
        match tokio::time::timeout(Duration::from_millis(200), rx.recv()).await {
            Ok(Some(Out::Footer(_))) | Err(_) => {}
            Ok(Some(o)) => out.push(
                format!("{o:?}")
                    .split(['(', ' '])
                    .next()
                    .unwrap_or_default()
                    .to_string(),
            ),
            Ok(None) => break,
        }
    }
    out
}

// 12.14 (#E449) client half: the server closes the stream with `session.revoked` after a group move; the app's
// session still works, so it reloads its state and reconnects instead of signing out. A revoked device signs out.
#[tokio::test]
async fn stream_closed_by_the_server_signs_out_only_when_the_session_is_gone() {
    use wiremock::matchers::{header, method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};
    // Keyed on Last-Event-ID, not on call order: a stream attempt that times out on a slow runner retries with
    // id 7 and still gets the revoke.
    // never-sign-users-out D2: a 401 signs out only when Keycloak refuses the refresh with `invalid_grant`.
    for (me, want) in [(200, ["Resync", "Event"]), (401, ["SignedOut", ""])] {
        let server = MockServer::start().await;
        Mock::given(method("POST"))
            .and(path("/auth/realms/k/protocol/openid-connect/token"))
            .respond_with(
                ResponseTemplate::new(400)
                    .set_body_json(serde_json::json!({"error": "invalid_grant"})),
            )
            .mount(&server)
            .await;
        let sse = |body: &str| {
            ResponseTemplate::new(200)
                .insert_header("content-type", "text/event-stream")
                .set_body_string(body.to_string())
        };
        Mock::given(method("GET"))
            .and(path("/api/app/events"))
            .and(header("Last-Event-ID", "7"))
            .respond_with(sse("id: 8\nevent: session.revoked\ndata: {}\n\n"))
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/api/app/events"))
            .and(header("Last-Event-ID", "8"))
            .respond_with(sse("id: 9\nevent: ask.received\ndata: {}\n\n"))
            .mount(&server)
            .await;
        Mock::given(method("GET"))
            .and(path("/api/app/me"))
            .respond_with(ResponseTemplate::new(me).set_body_json(serde_json::json!({})))
            .mount(&server)
            .await;
        let (task, mut rx) = run_against(&server, 7).await;
        let want: Vec<String> = want
            .iter()
            .filter(|w| !w.is_empty())
            .map(|w| w.to_string())
            .collect();
        assert_eq!(next_kinds(&mut rx, want.len()).await, want, "me {me}");
        task.abort();
    }
}

// never-sign-users-out D2: a 401 on the stream (expired token after a sleep) renews the token and reconnects; it is
// not a sign-out while Keycloak still accepts the session.
#[tokio::test]
async fn stream_401_renews_the_token_and_reconnects() {
    use wiremock::matchers::{header, method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path("/auth/realms/k/protocol/openid-connect/token"))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            serde_json::json!({"access_token": "at2", "expires_in": 300, "refresh_token": "rt2"}),
        ))
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .and(header("authorization", "Bearer at"))
        .respond_with(ResponseTemplate::new(401))
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .and(header("authorization", "Bearer at2"))
        .respond_with(
            ResponseTemplate::new(200)
                .insert_header("content-type", "text/event-stream")
                .set_body_string("id: 8\nevent: ask.received\ndata: {}\n\n"),
        )
        .mount(&server)
        .await;
    let (task, mut rx) = run_against(&server, 7).await;
    assert_eq!(next_kinds(&mut rx, 1).await, ["Event"]);
    task.abort();
}

// 12.74 (#X446) client half: `resync` carries the server's latest id, which may equal the app's last id; the app
// still reloads.
#[tokio::test]
async fn resync_at_the_last_id_still_reloads() {
    use wiremock::matchers::{method, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/app/events"))
        .respond_with(
            ResponseTemplate::new(200)
                .insert_header("content-type", "text/event-stream")
                .set_body_string("id: 41\nevent: resync\ndata: {}\n\n"),
        )
        .mount(&server)
        .await;
    let (task, mut rx) = run_against(&server, 41).await;
    assert_eq!(next_kinds(&mut rx, 1).await, ["Resync"]);
    task.abort();
}

// 12.12 (#E447) / 10.68 (#X319): the refresh token is in the keychain or in memory, never in app files.
#[tokio::test]
async fn refresh_token_never_written_to_files() {
    use keyconnect_desktop::oidc::{Oidc, TokenResponse};
    use keyconnect_desktop::tokens::{MemoryStore, SecretStore, StoreError, Tokens};
    use std::sync::Arc;
    struct NoKeychain;
    impl SecretStore for NoKeychain {
        fn get(&self, _: &str) -> Result<Option<String>, StoreError> {
            Err(StoreError("no secret service".into()))
        }
        fn set(&self, _: &str, _: &str) -> Result<(), StoreError> {
            Err(StoreError("no secret service".into()))
        }
        fn delete(&self, _: &str) -> Result<(), StoreError> {
            Err(StoreError("no secret service".into()))
        }
    }
    let secret = "rt-SECRET-123";
    for (store, remembered) in [
        (
            Arc::new(MemoryStore::default()) as Arc<dyn SecretStore>,
            true,
        ),
        (Arc::new(NoKeychain), false),
    ] {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("settings.json");
        let s = settings::Settings {
            server: Some("https://keyconnect.example.com".into()),
            used_servers: vec!["https://keyconnect.example.com".into()],
            ..Default::default()
        };
        s.save(&path).unwrap();
        let tokens = Tokens::new(
            Oidc::new("https://keyconnect.example.com/auth/realms/k", "kc-desktop"),
            store.clone(),
            "https://keyconnect.example.com",
        );
        tokens
            .signed_in(TokenResponse {
                access_token: "at".into(),
                expires_in: 300,
                refresh_token: Some(secret.into()),
            })
            .await;
        s.save(&path).unwrap();
        assert_eq!(tokens.remembered(), remembered);
        if remembered {
            assert_eq!(
                store
                    .get("https://keyconnect.example.com")
                    .unwrap()
                    .as_deref(),
                Some(secret)
            );
        }
        for f in std::fs::read_dir(dir.path()).unwrap() {
            assert!(!std::fs::read_to_string(f.unwrap().path())
                .unwrap()
                .contains(secret));
        }
        // Next start: nothing remembered without a keychain, so the app asks for sign-in.
        let next = Tokens::new(
            Oidc::new("https://keyconnect.example.com/auth/realms/k", "kc-desktop"),
            store,
            "https://keyconnect.example.com",
        );
        assert_eq!(next.has_session().await, remembered);
        assert_eq!(
            settings::Settings::load(&path).server.as_deref(),
            Some("https://keyconnect.example.com")
        );
    }
}

// The page the browser shows after the redirect: a full KeyConnect-styled page that follows the system theme, is
// self-contained (nothing fetched from the network, no script) and sends the person back to the app.
#[tokio::test]
async fn loopback_done_page_is_a_styled_self_contained_page() {
    let lb = loopback::bind(0).await.unwrap();
    let port = lb.port();
    let waiter = tokio::spawn(wait(lb, "/callback".into(), "S".into()));
    let resp = get(&format!("127.0.0.1:{port}"), "/callback?state=S&code=c").await;
    waiter.await.unwrap();
    let body = resp.split("\r\n\r\n").nth(1).unwrap();
    assert!(body.starts_with("<!doctype html>"));
    assert!(body.contains("<title>Signed in · KeyConnect</title>"));
    assert!(body.contains("default-src 'none'")); // CSP: inline style only, no script, no fetches
    assert!(body.contains("prefers-color-scheme: dark"));
    assert!(
        body.contains("<link rel=\"icon\" href=\"data:image/svg+xml;base64,")
            && body.contains("img-src data:")
    );
    assert!(body.contains("Go back to KeyConnect"));
    assert!(!body.contains("<script") && !body.contains("http://") && !body.contains("https://"));
}

// desktop-keep-login: the remembered server values survive a save and a load (the next start reads them).
#[test]
fn remembered_server_values_round_trip() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("settings.json");
    let mut s = settings::Settings::default();
    s.upsert_account(
        "https://keyconnect.example.com",
        "https://keyconnect.example.com/auth/realms/keyconnect",
        "kc-desktop",
        "u-ben",
        "Ben",
        None,
        1,
        &mut || "a1".into(),
    );
    s.save(&path).unwrap();
    let back = settings::Settings::load(&path);
    assert_eq!(back, s);
    assert!(back.active_account().unwrap().1.issuer.is_some());
    assert_eq!(back.used_servers, vec!["https://keyconnect.example.com"]);
}

/// Fake KeyConnect for the footer tests (fix-desktop-reconnecting 2.4/3.1): raw TCP so the event stream can be
/// written as time passes. 1 simulated second = 10 ms (heartbeat 300 ms, silence 900 ms, poll 600 ms).
#[derive(Clone, Copy)]
enum Fake {
    /// Heartbeat every 30 s, forever.
    Beats,
    /// 3 heartbeats, then the stream stays open but silent and every other request gets 503.
    StopsAfter3,
    /// Every stream ends at once (a proxy cutting it); polls answer.
    CutAtOnce,
}

struct FakeServer {
    uri: String,
    streams: std::sync::Arc<AtomicUsize>,
    polls: std::sync::Arc<AtomicUsize>,
    stopped_at: std::sync::Arc<std::sync::Mutex<Option<Instant>>>,
}

async fn fake_server(mode: Fake) -> FakeServer {
    let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let uri = format!("http://{}", l.local_addr().unwrap());
    let streams = std::sync::Arc::new(AtomicUsize::new(0));
    let polls = std::sync::Arc::new(AtomicUsize::new(0));
    let stopped_at = std::sync::Arc::new(std::sync::Mutex::new(None));
    let (st, po, sa) = (streams.clone(), polls.clone(), stopped_at.clone());
    tokio::spawn(async move {
        loop {
            let (mut sock, _) = l.accept().await.unwrap();
            let (st, po, sa) = (st.clone(), po.clone(), sa.clone());
            tokio::spawn(async move {
                let mut buf = vec![0u8; 8192];
                let mut req = Vec::new();
                while !req.windows(4).any(|w| w == b"\r\n\r\n") {
                    match sock.read(&mut buf).await {
                        Ok(0) | Err(_) => return,
                        Ok(n) => req.extend_from_slice(&buf[..n]),
                    }
                }
                let req = String::from_utf8_lossy(&req).to_lowercase();
                let down = matches!(mode, Fake::StopsAfter3) && sa.lock().unwrap().is_some();
                let head = |status: &str, ctype: &str, extra: &str| {
                    format!("HTTP/1.1 {status}\r\ncontent-type: {ctype}\r\n{extra}\r\n")
                };
                if req.contains("accept: text/event-stream") {
                    st.fetch_add(1, Ordering::SeqCst);
                    if down {
                        let _ = sock
                            .write_all(
                                head(
                                    "503 Service Unavailable",
                                    "text/plain",
                                    "content-length: 0\r\nconnection: close\r\n",
                                )
                                .as_bytes(),
                            )
                            .await;
                        return;
                    }
                    let _ = sock
                        .write_all(
                            head("200 OK", "text/event-stream", "connection: close\r\n").as_bytes(),
                        )
                        .await;
                    match mode {
                        Fake::CutAtOnce => {}
                        Fake::Beats | Fake::StopsAfter3 => {
                            let mut last = Instant::now();
                            for i in 0.. {
                                tokio::time::sleep(Duration::from_millis(300)).await;
                                if matches!(mode, Fake::StopsAfter3) && i == 3 {
                                    *sa.lock().unwrap() = Some(last); // the last heartbeat sent
                                    tokio::time::sleep(Duration::from_secs(60)).await;
                                    // open, silent
                                }
                                if sock.write_all(b": keepalive\n\n").await.is_err() {
                                    return;
                                }
                                last = Instant::now();
                            }
                        }
                    }
                } else {
                    po.fetch_add(1, Ordering::SeqCst);
                    let reply = if down {
                        head(
                            "503 Service Unavailable",
                            "text/plain",
                            "content-length: 0\r\nconnection: close\r\n",
                        )
                    } else {
                        let body = r#"{"events":[],"resync":false}"#;
                        format!(
                            "{}{body}",
                            head(
                                "200 OK",
                                "application/json",
                                &format!("content-length: {}\r\nconnection: close\r\n", body.len())
                            )
                        )
                    };
                    let _ = sock.write_all(reply.as_bytes()).await;
                }
            });
        }
    });
    FakeServer {
        uri,
        streams,
        polls,
        stopped_at,
    }
}

/// Runs the app's event loop against `uri` for `for_` and returns each footer change with its time.
async fn footers(uri: &str, for_: Duration) -> Vec<(Instant, Footer)> {
    let tokens = std::sync::Arc::new(keyconnect_desktop::tokens::Tokens::new(
        keyconnect_desktop::oidc::Oidc::new("https://unused/auth/realms/k", "kc-desktop"),
        std::sync::Arc::new(keyconnect_desktop::tokens::MemoryStore::default()),
        "k",
    ));
    tokens
        .signed_in(keyconnect_desktop::oidc::TokenResponse {
            access_token: "at".into(),
            expires_in: 3600,
            refresh_token: Some("rt".into()),
        })
        .await;
    let api = std::sync::Arc::new(keyconnect_desktop::api::Api::new(uri, Some(tokens)));
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let timing = Timing {
        silence: Duration::from_millis(900),
        poll: Duration::from_millis(600),
        tick: Duration::from_millis(10),
        retry_min: Duration::from_millis(10),
    };
    let task = tokio::spawn(events::run(api, 0, timing, tx));
    let mut out = vec![];
    let end = Instant::now() + for_;
    while let Ok(o) = tokio::time::timeout_at(end, rx.recv()).await {
        match o {
            Some(Out::Footer(f)) => out.push((Instant::now(), f)),
            Some(_) => {}
            None => break,
        }
    }
    task.abort();
    out
}

// 2.4: heartbeats every 30 s for 10 simulated minutes keep "Connected" the whole time.
#[tokio::test]
async fn heartbeats_keep_connected_for_ten_minutes() {
    let f = fake_server(Fake::Beats).await;
    let seen = footers(&f.uri, Duration::from_millis(6_000)).await;
    assert!(!seen.is_empty());
    assert!(
        seen.iter().all(|(_, s)| *s == Footer::Connected),
        "{seen:?}"
    );
    assert_eq!(f.streams.load(Ordering::SeqCst), 1);
    assert_eq!(f.polls.load(Ordering::SeqCst), 0);
}

// 2.4: the server stops answering (stream silent, then 503 everywhere): "Reconnecting…" once neither stream nor poll
// worked for 60 s; the silent stream counts as down after 90 s.
#[tokio::test]
async fn server_gone_shows_reconnecting_after_a_minute_without_contact() {
    let f = fake_server(Fake::StopsAfter3).await;
    let seen = footers(&f.uri, Duration::from_millis(5_000)).await;
    let stopped = f.stopped_at.lock().unwrap().expect("heartbeats stopped"); // last contact
    let first = seen
        .iter()
        .find(|(_, s)| *s == Footer::Reconnecting)
        .unwrap_or_else(|| panic!("{seen:?}"))
        .0;
    let after = first.duration_since(stopped);
    assert!(after >= Duration::from_millis(600), "{after:?}");
    assert!(after <= Duration::from_millis(2_500), "{after:?}"); // 90 s silence + poll + slack (loaded runner)
    assert!(
        seen.iter()
            .filter(|(t, _)| *t < first)
            .all(|(_, s)| *s == Footer::Connected),
        "{seen:?}"
    );
}

// 3.1: a proxy that ends every stream at once: polls keep "Connected", the app retries with backoff (not in a loop)
// and polls only every 60 s.
#[tokio::test]
async fn stream_cut_at_once_stays_connected_and_backs_off() {
    let f = fake_server(Fake::CutAtOnce).await;
    let seen = footers(&f.uri, Duration::from_millis(3_000)).await;
    assert!(
        seen.iter().all(|(_, s)| *s == Footer::Connected),
        "{seen:?}"
    );
    let (streams, polls) = (
        f.streams.load(Ordering::SeqCst),
        f.polls.load(Ordering::SeqCst),
    );
    assert!((5..=12).contains(&streams), "{streams} stream attempts");
    assert!((1..=7).contains(&polls), "{polls} polls");
}
