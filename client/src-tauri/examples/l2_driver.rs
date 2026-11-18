//! L2 test driver: runs the app's Rust flows (`session`, `tokens`, `api`) without the Tauri window so
//! `tests/integration/test_desktop_*.py` can drive them against the stack. One JSON command per stdin line,
//! one JSON line per answer on stdout; `{"event": ...}` lines report progress (authorize URL, late revoke).
//!
//! Commands: `discover {server}`, `sign_in {server, issuer, client_id, label}` (answers when done), `cancel`
//! (aborts a pending sign-in), `provider_login {body}` (answers when done), `access`, `call {method, path}`,
//! `stored`, `sign_out {retry_ms}`.

use keyconnect_desktop::api::{Api, ApiError, PublicConfig};
use keyconnect_desktop::login::{self, ProviderLoginError};
use keyconnect_desktop::session::{self, Connected};
use keyconnect_desktop::tokens::{MemoryStore, SecretStore};
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::sync::Mutex;
use tokio::task::JoinHandle;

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
    let conn: Arc<Mutex<Option<Connected>>> = Arc::default();
    let mut signin: Option<JoinHandle<()>> = None;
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
                let (store, conn, server, label): (Arc<dyn SecretStore>, _, _, _) =
                    (store.clone(), conn.clone(), server.clone(), s("label"));
                // Runs beside the command loop so `cancel` can abort it like the wizard's Cancel button.
                signin = Some(tokio::spawn(async move {
                    out(
                        match session::sign_in(&server, &cfg, store, &label, open).await {
                            Ok(c) => {
                                *conn.lock().await = Some(c);
                                json!({"ok": true})
                            }
                            Err(e) => json!({"error": format!("{e:?}")}),
                        },
                    )
                }));
            }
            "provider_login" => {
                let Some(api) = conn.lock().await.as_ref().map(|c| c.api.clone()) else {
                    out(json!({"error": "signed_out"}));
                    continue;
                };
                let body = c["body"].clone();
                // Waits for the redirect beside the command loop; answers when the login ends.
                tokio::spawn(async move {
                    let open = |url: &str| {
                        out(json!({"event": "authorize", "url": url}));
                        Ok(())
                    };
                    out(match login::provider_login(&api, body, open).await {
                        Ok(v) => json!({"ok": true, "body": v}),
                        Err(ProviderLoginError::PortBusy(p)) => {
                            json!({"error": "port_busy", "message": p.to_string()})
                        }
                        Err(ProviderLoginError::Api(e)) => api_error(&e),
                        Err(e) => json!({"error": format!("{e:?}")}),
                    })
                });
            }
            "cancel" => {
                if let Some(t) = signin.take() {
                    t.abort();
                    let _ = t.await;
                }
                out(json!({"ok": true}))
            }
            "access" => out(match &*conn.lock().await {
                Some(c) => match c.tokens.access_token().await {
                    Ok(_) => json!({"ok": true}),
                    Err(e) => api_error(&e),
                },
                None => json!({"error": "signed_out"}),
            }),
            "call" => {
                let api = conn
                    .lock()
                    .await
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
                let Some(signed_in) = conn.lock().await.take() else {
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
