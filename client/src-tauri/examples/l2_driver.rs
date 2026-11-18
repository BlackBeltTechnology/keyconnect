//! L2 test driver: runs the app's Rust flows (`session`, `tokens`, `api`) without the Tauri window so
//! `tests/integration/test_desktop_*.py` can drive them against the stack. One JSON command per stdin line,
//! one JSON line per answer on stdout; `{"event": ...}` lines report progress (authorize URL, late revoke).
//!
//! Commands: `discover {server}`, `sign_in {server, issuer, client_id, label}`, `access`, `call {method, path}`,
//! `stored`, `sign_out {retry_ms}`.

use keyconnect_desktop::api::{Api, ApiError, PublicConfig};
use keyconnect_desktop::session::{self, Connected};
use keyconnect_desktop::tokens::{MemoryStore, SecretStore};
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, BufReader};

fn out(v: Value) {
    println!("{v}");
}

fn api_error(e: &ApiError) -> Value {
    match e {
        ApiError::Http { status, .. } => json!({"error": "http", "status": status}),
        ApiError::MustUpdate => json!({"error": "must_update"}),
        ApiError::SignedOut => json!({"error": "signed_out"}),
        ApiError::Network(m) => json!({"error": "network", "message": m}),
        ApiError::Decode(m) => json!({"error": "decode", "message": m}),
    }
}

#[tokio::main]
async fn main() {
    let store = Arc::new(MemoryStore::default());
    let mut conn: Option<Connected> = None;
    let mut server = String::new();
    let mut lines = BufReader::new(tokio::io::stdin()).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        let Ok(c) = serde_json::from_str::<Value>(&line) else {
            out(json!({"error": "bad command"}));
            continue;
        };
        let s = |k: &str| c[k].as_str().unwrap_or_default().to_string();
        match s("cmd").as_str() {
            "discover" => out(match session::discover(&s("server")).await {
                Ok(d) => json!({"ok": true, "must_update": d.must_update}),
                Err(e) => json!({"error": format!("{e:?}").to_lowercase()}),
            }),
            "sign_in" => {
                server = s("server");
                let cfg: PublicConfig = serde_json::from_value(json!({
                    "issuer": s("issuer"), "desktop_client_id": s("client_id"), "web_client_id": "kc-web",
                    "api_version": "1.0", "min_app_version": "0.0.0", "features": [], "update_manifest_url": "",
                }))
                .expect("config");
                let open = |url: String| {
                    out(json!({"event": "authorize", "url": url}));
                    Ok(())
                };
                let store: Arc<dyn SecretStore> = store.clone();
                out(
                    match session::sign_in(&server, &cfg, store, &s("label"), open).await {
                        Ok(c) => {
                            conn = Some(c);
                            json!({"ok": true})
                        }
                        Err(e) => json!({"error": format!("{e:?}")}),
                    },
                )
            }
            "access" => out(match &conn {
                Some(c) => match c.tokens.access_token().await {
                    Ok(_) => json!({"ok": true}),
                    Err(e) => api_error(&e),
                },
                None => json!({"error": "signed_out"}),
            }),
            "call" => {
                let api = conn
                    .as_ref()
                    .map(|c| c.api.clone())
                    .unwrap_or_else(|| Arc::new(Api::new(&server, None)));
                out(match api.proxy(&s("method"), &s("path"), None).await {
                    Ok(v) => json!({"ok": true, "body": v}),
                    Err(e) => api_error(&e),
                })
            }
            "stored" => out(json!({"refresh": store.get(&server).ok().flatten().is_some()})),
            "sign_out" => {
                let every = Duration::from_millis(c["retry_ms"].as_u64().unwrap_or(1000));
                let Some(signed_in) = conn.take() else {
                    out(json!({"error": "signed_out"}));
                    continue;
                };
                let task = session::sign_out(signed_in.api.clone(), every).await;
                out(json!({"ok": true, "retrying": task.is_some()}));
                if let Some(t) = task {
                    tokio::spawn(async move {
                        if let Ok(Ok(())) = t.await {
                            out(json!({"event": "revoked"}));
                        }
                    });
                }
            }
            other => out(json!({"error": format!("unknown command {other}")})),
        }
    }
}
