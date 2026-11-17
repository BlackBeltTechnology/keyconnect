//! L1 exemplar for the desktop core: plain `cargo test` against the library crate. Copy this shape.

#[test]
fn app_version_matches_cargo_manifest() {
    assert_eq!(keyconnect_desktop::app_version(), env!("CARGO_PKG_VERSION"));
}
