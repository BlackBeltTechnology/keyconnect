//! Task 12.2: the API client is generated from `server/api/openapi.json` at build time; a breaking server change
//! (a field the app uses removed) must fail the build. Slow (own target dir), so CI runs it with `--ignored`.

use std::path::Path;
use std::process::Command;

#[test]
#[ignore = "slow: compiles the crate against a mutated spec; CI runs it with --ignored"]
fn breaking_server_change_fails_the_build() {
    let crate_dir = Path::new(env!("CARGO_MANIFEST_DIR"));
    let spec_path = crate_dir.join("../../server/api/openapi.json");
    let mut spec: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(&spec_path).unwrap()).unwrap();
    let cfg = &mut spec["components"]["schemas"]["PublicConfig"];
    cfg["properties"]
        .as_object_mut()
        .unwrap()
        .remove("desktop_client_id")
        .expect("PublicConfig.desktop_client_id exists");
    cfg["required"]
        .as_array_mut()
        .unwrap()
        .retain(|v| v != "desktop_client_id");
    let dir = tempfile::tempdir().unwrap();
    let broken = dir.path().join("openapi.json");
    std::fs::write(&broken, serde_json::to_vec(&spec).unwrap()).unwrap();

    let check = |spec: &Path| {
        Command::new(env!("CARGO"))
            .args(["check", "--lib", "--quiet", "--manifest-path"])
            .arg(crate_dir.join("Cargo.toml"))
            .env("CARGO_TARGET_DIR", crate_dir.join("target/codegen-check"))
            .env("KC_OPENAPI_JSON", spec)
            .output()
            .unwrap()
    };
    let ok = check(&spec_path);
    assert!(
        ok.status.success(),
        "unchanged spec must build: {}",
        String::from_utf8_lossy(&ok.stderr)
    );
    let out = check(&broken);
    assert!(
        !out.status.success(),
        "a removed field the app uses must break the build"
    );
    assert!(String::from_utf8_lossy(&out.stderr).contains("desktop_client_id"));
}
