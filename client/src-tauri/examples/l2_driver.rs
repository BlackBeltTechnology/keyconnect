//! L2 test driver: runs the app's Rust flows (`session`, `tokens`, `api`) without the Tauri window so
//! `tests/integration/test_desktop_*.py` can drive them against the stack. One JSON command per stdin line,
//! one JSON line per answer on stdout; `{"event": ...}` lines report progress (authorize URL, late revoke).
//!
//! Commands: `discover {server}`, `sign_in {server, issuer, client_id, label}` (answers when done), `cancel`
//! (aborts a pending sign-in), `provider_login {body}` (answers when done), `access`, `call {method, path, body}`,
//! `stored`, `sign_out {retry_ms}`, `events {last_id, silence_ms, poll_ms, tick_ms}` (runs `events::run`; each
//! output is an `{"event": "sse", ...}` line), `events_stop`, `label_ok {label}` (Settings check),
//! `restart {issuer, client_id}` (app start with the stored session), `link {url}` then `answer_link {yes, via}` (server switch: sign out, discover, sign in at the new server). `sign_in` takes `label`, or `os_name` and `setting`.

use keyconnect_desktop::api::{Api, ApiError, PublicConfig};
use keyconnect_desktop::deeplink;
use keyconnect_desktop::device;
use keyconnect_desktop::events::{self, Out, Timing};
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
        ApiError::Http { status, detail } => json!({
            "error": "http", "status": status, "message": detail.as_ref().map(|d| d.message.clone()),
        }),
        ApiError::MustUpdate => json!({"error": "must_update"}),
        ApiError::SignedOut => json!({"error": "signed_out"}),
        ApiError::Network(m) => json!({"error": "network", "message": m}),
        ApiError::Decode(m) => json!({"error": "decode", "message": m}),
    }
}

/// The label the app sends: `label` as is, or the Settings value (`setting`) over the OS name (`os_name`).
fn label(c: &Value) -> String {
    match c["os_name"].as_str() {
        Some(os) => device::effective_label(c["setting"].as_str(), os),
        None => c["label"].as_str().unwrap_or_default().into(),
    }
}

/// The wizard's sign-in step beside the command loop (so `cancel` can abort it); answers when done.
fn spawn_sign_in(
    store: Arc<MemoryStore>,
    conn: Arc<Mutex<Option<Connected>>>,
    server: String,
    cfg: PublicConfig,
    label: String,
    fresh: bool,
) -> JoinHandle<()> {
    let open = |url: String| {
        out(json!({"event": "authorize", "url": url}));
        Ok(())
    };
    tokio::spawn(async move {
        let store: Arc<dyn SecretStore> = store;
        out(
            match session::sign_in(&server, &cfg, store, &label, fresh, open).await {
                Ok(c) => {
                    *conn.lock().await = Some(c);
                    json!({"ok": true})
                }
                Err(e) => json!({"error": format!("{e:?}")}),
            },
        )
    })
}

#[tokio::main]
async fn main() {
    let store = Arc::new(MemoryStore::default());
    let conn: Arc<Mutex<Option<Connected>>> = Arc::default();
    let mut signin: Option<JoinHandle<()>> = None;
    let mut stream: Vec<JoinHandle<()>> = vec![];
    let mut server = String::new();
    let mut pending: Option<String> = None;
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
                signin = Some(spawn_sign_in(
                    store.clone(),
                    conn.clone(),
                    server.clone(),
                    cfg,
                    label(&c),
                    c["fresh"].as_bool().unwrap_or(false),
                ));
            }
            "link" => out(match deeplink::parse(&s("url")) {
                Ok(target) => {
                    let current = conn.lock().await.as_ref().map(|_| server.clone());
                    let next = deeplink::decide(&target, current.as_deref(), &[]);
                    pending = Some(target);
                    json!({"next": format!("{next:?}")})
                }
                Err(e) => json!({"error": format!("{e:?}")}),
            }),
            // The shell's `answer_link`, then the wizard's sign-in step: no -> nothing; yes -> sign out here,
            // read the new server's config and start the sign-in there.
            "answer_link" => {
                let Some(target) = pending.take() else {
                    out(json!({"error": "no link"}));
                    continue;
                };
                if !c["yes"].as_bool().unwrap_or(false) {
                    out(json!({"ok": true}));
                    continue;
                }
                if let Some(old) = conn.lock().await.take() {
                    let _ = session::sign_out(old.api.clone(), Duration::from_secs(1)).await;
                }
                // `via`: the L2 stack has no TLS, so the test names the plain-http origin standing in for the
                // link's https server.
                let target = c["via"].as_str().map(str::to_string).unwrap_or(target);
                match session::discover(&target).await {
                    Ok(d) => {
                        server = target;
                        out(json!({"ok": true}));
                        signin = Some(spawn_sign_in(
                            store.clone(),
                            conn.clone(),
                            server.clone(),
                            d.config,
                            label(&c),
                            c["fresh"].as_bool().unwrap_or(false),
                        ));
                    }
                    Err(e) => out(json!({"error": format!("{e:?}")})),
                }
            }
            // App start with the stored session (`session::resume`, as the shell does at launch).
            "restart" => {
                let remembered = Some((s("issuer"), s("client_id")));
                let resumed = session::resume(&server, remembered, store.clone()).await;
                out(match resumed {
                    session::ResumeOutcome::Resumed(r) => {
                        let must_update = r.must_update;
                        *conn.lock().await = Some(r.conn);
                        json!({"ok": true, "must_update": must_update, "version": keyconnect_desktop::app_version()})
                    }
                    session::ResumeOutcome::NeedsSignIn { .. } => json!({"error": "signed_out"}),
                    session::ResumeOutcome::Mismatch => json!({"error": "mismatch"}),
                })
            }
            "provider_login" => {
                let Some(api) = conn.lock().await.as_ref().map(|c| c.api.clone()) else {
                    out(json!({"error": "signed_out"}));
                    continue;
                };
                let body = c["body"].clone();
                let device_code = c["device_code"].as_bool().unwrap_or(false);
                // Waits for the redirect beside the command loop; answers when the login ends.
                tokio::spawn(async move {
                    let open = |url: &str| {
                        out(json!({"event": "authorize", "url": url}));
                        Ok(())
                    };
                    out(match login::provider_login(&api, body, open).await {
                        Ok(v) => json!({"ok": true, "body": v}),
                        Err(ProviderLoginError::PortBusy(p)) => {
                            let mut v = login::port_busy_state(&p, device_code);
                            v["error"] = json!("port_busy");
                            v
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
                let body = Some(c["body"].clone()).filter(|b| !b.is_null());
                out(match api.proxy(&s("method"), &s("path"), body).await {
                    Ok(v) => json!({"ok": true, "body": v}),
                    Err(e) => api_error(&e),
                })
            }
            "events" => {
                let Some(api) = conn.lock().await.as_ref().map(|c| c.api.clone()) else {
                    out(json!({"error": "signed_out"}));
                    continue;
                };
                let ms = |k: &str, d: u64| Duration::from_millis(c[k].as_u64().unwrap_or(d));
                let t = Timing {
                    silence: ms("silence_ms", 90_000),
                    poll: ms("poll_ms", 60_000),
                    tick: ms("tick_ms", 1_000),
                };
                let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
                let run = tokio::spawn(events::run(api, c["last_id"].as_i64().unwrap_or(0), t, tx));
                let fwd = tokio::spawn(async move {
                    while let Some(o) = rx.recv().await {
                        out(match o {
                            Out::Event(e) => {
                                json!({"event": "sse", "kind": "event", "id": e.id, "type": e.type_, "data": e.data})
                            }
                            Out::Footer(f) => {
                                json!({"event": "sse", "kind": "footer", "footer": f})
                            }
                            Out::Resync => json!({"event": "sse", "kind": "resync"}),
                            Out::SignedOut => json!({"event": "sse", "kind": "signed_out"}),
                            Out::MustUpdate => json!({"event": "sse", "kind": "must_update"}),
                        })
                    }
                });
                stream.drain(..).for_each(|t| t.abort());
                stream = vec![run, fwd];
                out(json!({"ok": true}))
            }
            "events_stop" => {
                stream.drain(..).for_each(|t| t.abort());
                out(json!({"ok": true}))
            }
            "label_ok" => out(json!({"ok": device::validate_label(&s("label")).is_ok()})),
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
