//! Opt-in (keep-server-on-sign-in 3.4): with local staging up (`ops/staging.sh up`) and its CA trusted by the OS,
//! `local::probe` offers it; set `KC_LOCAL_PROBE=found` (or `none` with the CA untrusted / staging down).
use keyconnect_desktop::local;

#[tokio::test]
async fn probe_against_local_staging() {
    let Ok(want) = std::env::var("KC_LOCAL_PROBE") else {
        return;
    };
    let got = local::probe().await;
    match want.as_str() {
        "found" => assert_eq!(got.as_deref(), Some(local::ORIGIN)),
        _ => assert_eq!(got, None),
    }
}
