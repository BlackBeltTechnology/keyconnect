//! Live server events (desktop-client "Live notifications from the server", "Stream heartbeat and resync",
//! "Connection state in the footer"): SSE on `/api/app/events` with `Last-Event-ID`; after 90 s without data
//! the stream counts as down, the app polls `/api/app/events?since=<last id>` every 60 s and retries the stream
//! quietly with backoff (1 s, doubling per short-lived stream, at most 60 s). The footer follows the last contact:
//! "Connected" while the stream or a poll reached the server in the last 60 s, else "Reconnecting…".

use crate::api::{Api, ApiError, EventOut, APP_HEADER};
use futures_util::StreamExt;
use std::sync::Arc;
use tokio::sync::mpsc::UnboundedSender;
use tokio::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Footer {
    Connected,
    Reconnecting,
    SignedOut,
}

pub fn footer_text(f: Footer, host: &str) -> String {
    match f {
        Footer::Connected => format!("Connected · {host}"),
        Footer::Reconnecting => format!("Reconnecting… · {host}"),
        Footer::SignedOut => "Signed out".into(),
    }
}

#[derive(Debug, Clone, Copy)]
pub struct Timing {
    /// No data for this long: the stream is down.
    pub silence: Duration,
    /// Poll interval while the stream is down; also how long the footer stays "Connected" without contact, and
    /// the longest wait between stream attempts.
    pub poll: Duration,
    /// Scheduler resolution while down.
    pub tick: Duration,
    /// First wait before reconnecting after a drop (doubles per stream that lasted less than `poll`).
    pub retry_min: Duration,
}

impl Default for Timing {
    fn default() -> Self {
        Timing {
            silence: Duration::from_secs(90),
            poll: Duration::from_secs(60),
            tick: Duration::from_secs(1),
            retry_min: Duration::from_secs(1),
        }
    }
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Due {
    pub poll: bool,
    pub reconnect: bool,
}

/// Connection state machine (pure; driven by `run`).
pub struct Link {
    t: Timing,
    last_id: i64,
    /// When the open stream opened (None: no stream open).
    opened: Option<Instant>,
    /// Last contact with the server: stream opened, stream data or a successful poll.
    last_ok: Option<Instant>,
    last_poll: Option<Instant>,
    /// Wait before the next stream attempt after the next drop.
    wait: Duration,
    next_try: Option<Instant>,
    signed_out: bool,
}

impl Link {
    pub fn new(last_id: i64, t: Timing) -> Self {
        Link {
            t,
            last_id,
            opened: None,
            last_ok: None,
            last_poll: None,
            wait: t.retry_min,
            next_try: None,
            signed_out: false,
        }
    }
    pub fn last_id(&self) -> i64 {
        self.last_id
    }
    /// True the first time an id above the last one is seen (each event processed once, in order).
    pub fn accept(&mut self, id: i64) -> bool {
        if id > self.last_id {
            self.last_id = id;
            true
        } else {
            false
        }
    }
    pub fn on_open(&mut self, now: Instant) {
        self.opened = Some(now);
        self.last_ok = Some(now);
    }
    pub fn on_data(&mut self, now: Instant) {
        self.last_ok = Some(now);
    }
    /// The stream ended or could not open; schedules the next attempt. Returns how long it was open.
    pub fn on_lost(&mut self, now: Instant) -> Option<Duration> {
        let lasted = self.opened.take().map(|o| now.duration_since(o));
        if lasted.is_some_and(|l| l >= self.t.poll) {
            self.wait = self.t.retry_min;
        }
        self.next_try = Some(now + self.wait);
        self.wait = (self.wait * 2).min(self.t.poll);
        lasted
    }
    pub fn on_poll(&mut self, now: Instant, ok: bool) {
        self.last_poll = Some(now);
        if ok {
            self.last_ok = Some(now);
        }
    }
    pub fn signed_out(&mut self) {
        self.signed_out = true;
    }
    /// What to do while the stream is down (nothing while it is open: `stream` watches the silence).
    pub fn due(&self, now: Instant) -> Due {
        if self.opened.is_some() {
            return Due::default();
        }
        Due {
            poll: self
                .last_poll
                .is_none_or(|p| now.duration_since(p) >= self.t.poll),
            reconnect: self.next_try.is_none_or(|n| now >= n),
        }
    }
    pub fn footer(&self, now: Instant) -> Footer {
        if self.signed_out {
            Footer::SignedOut
        } else if self
            .last_ok
            .is_some_and(|o| now.duration_since(o) <= self.t.poll)
        {
            Footer::Connected
        } else {
            Footer::Reconnecting
        }
    }
}

/// Incremental `text/event-stream` parser.
#[derive(Default)]
pub struct SseParser {
    buf: Vec<u8>,
    id: Option<i64>,
    event: String,
    data: String,
}

impl SseParser {
    pub fn push(&mut self, bytes: &[u8]) -> Vec<EventOut> {
        self.buf.extend_from_slice(bytes);
        let mut out = vec![];
        while let Some(nl) = self.buf.iter().position(|b| *b == b'\n') {
            let line: Vec<u8> = self.buf.drain(..=nl).collect();
            let line = String::from_utf8_lossy(&line);
            let line = line.trim_end_matches(['\n', '\r']);
            if line.is_empty() {
                if let Some(id) = self.id.take() {
                    let data = serde_json::from_str(&self.data).unwrap_or_default();
                    out.push(EventOut {
                        id,
                        type_: std::mem::take(&mut self.event),
                        data,
                    });
                }
                self.event.clear();
                self.data.clear();
            } else if line.starts_with(':') {
                // heartbeat comment
            } else {
                let (field, value) = line.split_once(':').unwrap_or((line, ""));
                let value = value.strip_prefix(' ').unwrap_or(value);
                match field {
                    "id" => self.id = value.parse().ok(),
                    "event" => self.event = value.into(),
                    "data" => {
                        if !self.data.is_empty() {
                            self.data.push('\n');
                        }
                        self.data.push_str(value)
                    }
                    _ => {}
                }
            }
        }
        out
    }
}

#[derive(Debug)]
pub enum Out {
    Event(EventOut),
    Footer(Footer),
    /// Resume id older than the kept events: reload accounts, gifts, queue and asks.
    Resync,
    SignedOut,
    MustUpdate,
}

enum Stop {
    SignedOut,
    MustUpdate,
    /// The server closed the stream (`session.revoked`): a revoked device, or a group or role change.
    Closed,
}

/// Handle one event; `Err` ends the loop.
fn handle(link: &mut Link, ev: EventOut, tx: &UnboundedSender<Out>) -> Result<(), Stop> {
    // `resync` carries the server's latest id, which may equal the app's last id: always reload.
    if ev.type_ == "resync" {
        link.accept(ev.id);
        let _ = tx.send(Out::Resync);
        return Ok(());
    }
    if !link.accept(ev.id) {
        return Ok(());
    }
    match ev.type_.as_str() {
        "session.revoked" => return Err(Stop::Closed),
        _ => {
            let _ = tx.send(Out::Event(ev));
        }
    }
    Ok(())
}

async fn stream(
    api: &Api,
    http: &reqwest::Client,
    link: &mut Link,
    tx: &UnboundedSender<Out>,
) -> Result<String, Stop> {
    let token = match api.bearer().await {
        Ok(t) => t,
        Err(ApiError::SignedOut) => return Err(Stop::SignedOut),
        Err(ApiError::MustUpdate) => return Err(Stop::MustUpdate),
        Err(_) => return Ok("no access token (server or Keycloak unreachable)".into()),
    };
    let resp = http
        .get(format!("{}/api/app/events", api.base()))
        .header(APP_HEADER, crate::app_version())
        .header("Accept", "text/event-stream")
        .header("Last-Event-ID", link.last_id().to_string())
        .bearer_auth(&token)
        .send()
        .await;
    let resp = match resp {
        Ok(r) => r,
        Err(e) => return Ok(format!("connect failed: {e}")),
    };
    match resp.status().as_u16() {
        200 => {}
        // Not a sign-out by itself: Keycloak decides; a renewed token reconnects (never-sign-users-out D2).
        401 => {
            return match api.renew(&token).await {
                Err(ApiError::SignedOut) => Err(Stop::SignedOut),
                Err(ApiError::MustUpdate) => Err(Stop::MustUpdate),
                Ok(_) => Ok("status 401, session token renewed".into()),
                Err(e) => Ok(format!("status 401, renewal failed: {e}")),
            }
        }
        426 => {
            api.set_must_update();
            return Err(Stop::MustUpdate);
        }
        s => return Ok(format!("status {s}")),
    }
    link.on_open(Instant::now());
    let _ = tx.send(Out::Footer(link.footer(Instant::now())));
    let mut body = resp.bytes_stream();
    let mut parser = SseParser::default();
    let why = loop {
        match tokio::time::timeout(link.t.silence, body.next()).await {
            Ok(Some(Ok(chunk))) => {
                link.on_data(Instant::now());
                for ev in parser.push(&chunk) {
                    handle(link, ev, tx)?;
                }
            }
            Ok(Some(Err(e))) => break format!("read failed: {e}"),
            Ok(None) => break "closed by the server or a proxy".into(),
            Err(_) => break format!("no data for {} s", link.t.silence.as_secs_f32()),
        }
    };
    Ok(why)
}

async fn poll(api: &Api, link: &mut Link, tx: &UnboundedSender<Out>) -> Result<(), Stop> {
    match api.events(Some(link.last_id())).await {
        Ok(page) => {
            link.on_poll(Instant::now(), true);
            if page.resync {
                let _ = tx.send(Out::Resync);
            }
            for ev in page.events {
                handle(link, ev, tx)?;
            }
            Ok(())
        }
        Err(ApiError::SignedOut) => Err(Stop::SignedOut),
        Err(ApiError::MustUpdate) => Err(Stop::MustUpdate),
        Err(_) => {
            link.on_poll(Instant::now(), false);
            Ok(())
        }
    }
}

/// After the server closed the stream: signed out only when the session is gone; a group or role change keeps
/// the session, so the app reloads its state and reconnects.
async fn after_close(api: &Api, tx: &UnboundedSender<Out>) -> Result<(), Stop> {
    match api.me().await {
        Err(ApiError::SignedOut) => Err(Stop::SignedOut),
        Err(ApiError::MustUpdate) => Err(Stop::MustUpdate),
        _ => {
            let _ = tx.send(Out::Resync);
            Ok(())
        }
    }
}

/// Runs until signed out or must-update; abort the task to stop it (sign-out, server switch).
pub async fn run(api: Arc<Api>, last_id: i64, t: Timing, tx: UnboundedSender<Out>) {
    let http = crate::api::http_client(None);
    let mut link = Link::new(last_id, t);
    let mut shown: Option<Footer> = None;
    let show = |link: &Link, shown: &mut Option<Footer>| {
        let f = link.footer(Instant::now());
        if *shown != Some(f) {
            *shown = Some(f);
            let _ = tx.send(Out::Footer(f));
        }
    };
    let stop = 'outer: loop {
        let why = match stream(&api, &http, &mut link, &tx).await {
            Ok(why) => why,
            Err(Stop::Closed) => match after_close(&api, &tx).await {
                Ok(()) => "closed by the server (session re-check)".into(),
                Err(s) => break s,
            },
            Err(s) => break s,
        };
        let now = Instant::now();
        let lasted = link.on_lost(now);
        // Diagnosis only (no token, no payload): why the live stream dropped and how long it lasted.
        match lasted {
            Some(l) => eprintln!(
                "keyconnect: event stream to {} ended after {:.0} s: {why}",
                api.base(),
                l.as_secs_f32()
            ),
            None => eprintln!(
                "keyconnect: event stream to {} did not open: {why}",
                api.base()
            ),
        }
        show(&link, &mut shown);
        loop {
            let due = link.due(Instant::now());
            if due.poll {
                match poll(&api, &mut link, &tx).await {
                    Err(Stop::Closed) => {
                        if let Err(s) = after_close(&api, &tx).await {
                            break 'outer s;
                        }
                    }
                    Err(s) => break 'outer s,
                    Ok(()) => {}
                }
            }
            show(&link, &mut shown);
            if due.reconnect {
                break;
            }
            tokio::time::sleep(t.tick).await;
        }
    };
    link.signed_out();
    let _ = tx.send(match stop {
        Stop::MustUpdate => Out::MustUpdate,
        Stop::SignedOut | Stop::Closed => Out::SignedOut,
    });
}
