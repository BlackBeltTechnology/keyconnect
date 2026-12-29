//! L1: which `keyconnect://signin` link the app asks about, and when it may send anything for it (task 8.22;
//! desktop-client "Sign-in started on the website", "Sign-in links to other servers"). `Waiting::answer` is the shell's
//! only source of a link to act on: None means no request.

use keyconnect_desktop::deeplink::{Next, SignIn, Waiting, SIGNIN_TTL};
use std::time::{Duration, Instant};

const A: &str = "https://a.example.com";
const B: &str = "https://b.example.com";

fn link(server: &str) -> SignIn {
    SignIn {
        server: server.into(),
        login: "7f0c8a52-1d2e-4c55-9a51-0d5b3e3c9a10".into(),
    }
}

fn used(servers: &[&str]) -> Vec<String> {
    servers.iter().map(|s| s.to_string()).collect()
}

/// A sign-in link to `server` arrives while signed in to `current`.
fn arrive(
    w: &mut Waiting,
    server: &str,
    current: Option<&str>,
    known: &[&str],
) -> Result<Next, String> {
    w.receive(
        server,
        Some(link(server)),
        current,
        &used(known),
        Instant::now(),
    )
}

#[test]
fn same_server_asks_and_is_answered_once() {
    let (mut w, now) = (Waiting::default(), Instant::now());
    assert_eq!(arrive(&mut w, A, Some(A), &[A]), Ok(Next::Nothing));
    assert_eq!(w.here(Some(A), now), Some(&link(A)));
    assert_eq!(w.answer(Some(A), now), Some(link(A)));
    assert_eq!(w.answer(Some(A), now), None);
}

#[test]
fn unknown_server_is_refused_with_a_note() {
    for current in [None, Some(A)] {
        let (mut w, now) = (Waiting::default(), Instant::now());
        let note = arrive(&mut w, B, current, &[A]).unwrap_err();
        assert!(note.contains("b.example.com") && note.contains("nothing was opened"));
        assert_eq!(
            w.answer(Some(B), now),
            None,
            "not even after a later sign-in there"
        );
    }
}

#[test]
fn a_refused_link_drops_the_one_waiting_before() {
    let mut w = Waiting::default();
    arrive(&mut w, A, Some(A), &[A]).unwrap();
    arrive(&mut w, B, Some(A), &[A]).unwrap_err();
    assert_eq!(w.here(Some(A), Instant::now()), None);
}

#[test]
fn another_known_server_asks_to_switch_first() {
    let (mut w, now) = (Waiting::default(), Instant::now());
    let next = arrive(&mut w, B, Some(A), &[A, B]);
    assert_eq!(next, Ok(Next::Switch("b.example.com".into())));
    assert_eq!(
        w.here(Some(A), now),
        None,
        "nothing to confirm before the switch"
    );
    assert_eq!(
        w.here(Some(B), now),
        Some(&link(B)),
        "asked after the switch"
    );
    // An answer while still on the first server sends nothing, now or later.
    assert_eq!(w.answer(Some(A), now), None);
    assert_eq!(w.answer(Some(B), now), None);
}

#[test]
fn no_to_the_switch_drops_the_link() {
    let mut w = Waiting::default();
    arrive(&mut w, B, Some(A), &[A, B]).unwrap();
    w.clear(); // the shell's `answer_link` with No
    assert_eq!(w.here(Some(B), Instant::now()), None);
}

#[test]
fn expires_after_ten_minutes() {
    assert_eq!(SIGNIN_TTL, Duration::from_secs(600));
    let (mut w, t0) = (Waiting::default(), Instant::now());
    w.receive(A, Some(link(A)), Some(A), &used(&[A]), t0)
        .unwrap();
    assert!(w
        .here(Some(A), t0 + SIGNIN_TTL - Duration::from_secs(1))
        .is_some());
    assert_eq!(w.here(Some(A), t0 + SIGNIN_TTL), None);
    assert_eq!(w.answer(Some(A), t0 + SIGNIN_TTL), None);
}

#[test]
fn signed_out_connects_first_and_then_asks() {
    let (mut w, now) = (Waiting::default(), Instant::now());
    assert_eq!(arrive(&mut w, A, None, &[A]), Ok(Next::Connect));
    assert_eq!(w.here(None, now), None);
    assert_eq!(w.here(Some(A), now), Some(&link(A)));
    assert_eq!(w.answer(None, now), None, "no request while signed out");
}

#[test]
fn a_plain_open_link_replaces_the_sign_in() {
    let (mut w, now) = (Waiting::default(), Instant::now());
    arrive(&mut w, A, Some(A), &[A]).unwrap();
    assert_eq!(
        w.receive(A, None, Some(A), &used(&[A]), now),
        Ok(Next::Nothing)
    );
    assert_eq!(w.here(Some(A), now), None);
}
