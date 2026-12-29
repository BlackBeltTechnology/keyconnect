//! L2 test driver: runs the app's Rust flows (`session`, `tokens`, `api`) without the Tauri window so
//! `tests/integration/test_desktop_*.py` can drive them against the stack. One JSON command per stdin line,
//! one JSON line per answer on stdout; `{"event": ...}` lines report progress (authorize URL, late revoke).
//!
//! Commands: `discover {server}`, `sign_in {server, issuer, client_id, label}` (answers when done), `cancel`
//! (aborts a pending sign-in), `provider_login {body}` and `page_login {url, via}` (answer when done), `access`, `call {method, path, body}`,
//! `stored`, `sign_out {retry_ms}`, `events {last_id, silence_ms, poll_ms, tick_ms}` (runs `events::run`; each
//! output is an `{"event": "sse", ...}` line), `events_stop`, `label_ok {label}` (Settings check),
//! `restart {issuer, client_id}` (app start with the stored session), `switch {server, user_id, issuer, client_id}`
//! (resume another remembered account), `link {url}` then `answer_link {yes, via}` (server switch: discover, sign in at the new server; the previous account keeps its session, desktop-remember-servers). `sign_in` takes `label`, or `os_name` and `setting`.
//! Like the shell, one account per person on a server: its token is under `refresh@<server>#<user id>`; a new sign-in first stores under a
//! pending `revoke@` key and becomes the account once `/api/app/me` answered; the replaced session is revoked.

use keyconnect_desktop::api::{Api, ApiError, PublicConfig};
use keyconnect_desktop::deeplink;
use keyconnect_desktop::device;
use keyconnect_desktop::events::{self, Out, Timing};
use keyconnect_desktop::login::{self, ProviderLoginError};
use keyconnect_desktop::session::{self, Connected};
use keyconnect_desktop::settings::{refresh_key, revoke_key, PendingRevoke};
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
    account: Arc<Mutex<String>>,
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
        let pending = revoke_key("signin");
        out(
            match session::sign_in(&server, &cfg, store.clone(), &pending, &label, fresh, open)
                .await
            {
                Ok(si) if si.me.is_ok() => {
                    let key = refresh_key(&format!("{server}#{}", si.me.as_ref().unwrap().user_id));
                    *account.lock().await = key.clone();
                    let old = store.get(&key).ok().flatten();
                    si.conn.tokens.rekey(&key).await;
                    // The replaced offline session is revoked (Keycloak revokes per session), so repeated
                    // sign-ins leave none; a failed revoke is retried like a sign-out's.
                    if let Some(old) = old {
                        if si.conn.tokens.oidc().revoke(&old).await.is_err() {
                            let p = PendingRevoke {
                                server: server.clone(),
                                issuer: cfg.issuer.clone(),
                                client_id: cfg.desktop_client_id.clone(),
                                since: 0,
                            };
                            let _ = store.set(&revoke_key("replaced"), &old);
                            retry(
                                p,
                                store.clone(),
                                revoke_key("replaced"),
                                Duration::from_secs(1),
                            );
                        }
                    }
                    *conn.lock().await = Some(si.conn);
                    json!({"ok": true})
                }
                Ok(si) => {
                    let e = si.me.err().unwrap();
                    si.conn.tokens.forget().await;
                    api_error(&e)
                }
                Err(e) => json!({"error": format!("{e:?}")}),
            },
        )
    })
}

/// `session::revoke_pending` every `every` (first try after one wait) until done; reports `{"event": "revoked"}`.
fn retry(p: PendingRevoke, store: Arc<dyn SecretStore>, key: String, every: Duration) {
    tokio::spawn(async move {
        loop {
            tokio::time::sleep(every).await;
            if session::revoke_pending(&p, store.clone(), &key).await {
                out(json!({"event": "revoked"}));
                return;
            }
        }
    });
}

#[tokio::main]
async fn main() {
    let store = Arc::new(MemoryStore::default());
    let conn: Arc<Mutex<Option<Connected>>> = Arc::default();
    let mut signin: Option<JoinHandle<()>> = None;
    let mut stream: Vec<JoinHandle<()>> = vec![];
    let mut server = String::new();
    // Keychain key of the account in use (set by a sign-in; `restart` and `stored` use it).
    let account: Arc<Mutex<String>> = Arc::default();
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
                    account.clone(),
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
                conn.lock().await.take();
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
                            account.clone(),
                            server.clone(),
                            d.config,
                            label(&c),
                            c["fresh"].as_bool().unwrap_or(false),
                        ));
                    }
                    Err(e) => out(json!({"error": format!("{e:?}")})),
                }
            }
            // Switch to another remembered account of this driver (`server` + `user_id`): its stored session
            // resumes without a browser sign-in; the current account is not revoked (desktop-remember-servers).
            "switch" => {
                server = s("server");
                *account.lock().await = refresh_key(&format!("{server}#{}", s("user_id")));
                let remembered = Some((s("issuer"), s("client_id")));
                let key = account.lock().await.clone();
                out(
                    match session::resume(&server, &key, remembered, store.clone()).await {
                        session::ResumeOutcome::Resumed(r) => {
                            *conn.lock().await = Some(r.conn);
                            json!({"ok": true})
                        }
                        session::ResumeOutcome::NeedsSignIn { .. } => {
                            json!({"error": "signed_out"})
                        }
                        session::ResumeOutcome::Mismatch => json!({"error": "mismatch"}),
                    },
                )
            }
            // App start with the stored session (`session::resume`, as the shell does at launch).
            "restart" => {
                let remembered = Some((s("issuer"), s("client_id")));
                let resumed = session::resume(
                    &server,
                    &account.lock().await.clone(),
                    remembered,
                    store.clone(),
                )
                .await;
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
            // "Continue" on a `keyconnect://signin` link. `via`: the plain-http origin standing in for the link's
            // server (no TLS in the L2 stack); another server than the current one is never contacted.
            "page_login" => {
                let Ok(link) = deeplink::parse_signin(&s("url")) else {
                    out(json!({"error": "bad link"}));
                    continue;
                };
                let target = c["via"].as_str().map(str::to_string).unwrap_or(link.server);
                let api = conn.lock().await.as_ref().map(|c| c.api.clone());
                let Some(api) = api.filter(|_| target == server) else {
                    out(json!({"error": "other_server"}));
                    continue;
                };
                tokio::spawn(async move {
                    let open = |url: &str| {
                        out(json!({"event": "authorize", "url": url}));
                        Ok(())
                    };
                    out(match login::page_login(&api, &link.login, open).await {
                        Ok(v) => json!({"ok": true, "body": v}),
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
                    retry_min: ms("retry_ms", 1_000),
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
            "stored" => {
                let key = account.lock().await.clone();
                out(json!({"refresh": store.get(&key).ok().flatten().is_some()}))
            }
            // The shell's Sign out: the token moves to a pending revoke, the account's entry is forgotten, then one
            // try now and retries every `retry_ms` while offline.
            "sign_out" => {
                let every = Duration::from_millis(c["retry_ms"].as_u64().unwrap_or(1000));
                let Some(signed_in) = conn.lock().await.take() else {
                    out(json!({"error": "signed_out"}));
                    continue;
                };
                let t = signed_in.tokens.clone();
                let Some(refresh) = t.refresh_token().await else {
                    out(json!({"ok": true, "retrying": false}));
                    continue;
                };
                let oidc = t.oidc().clone();
                let p = PendingRevoke {
                    server: server.clone(),
                    issuer: oidc.issuer.clone(),
                    client_id: oidc.client_id.clone(),
                    since: 0,
                };
                let key = revoke_key("signout");
                let store_dyn: Arc<dyn SecretStore> = store.clone();
                let _ = store_dyn.set(&key, &refresh);
                t.forget().await;
                let done = session::revoke_pending(&p, store_dyn.clone(), &key).await;
                out(json!({"ok": true, "retrying": !done}));
                if !done {
                    retry(p, store_dyn, key, every);
                }
            }
            other => out(json!({"error": format!("unknown command {other}")})),
        }
    }
}
