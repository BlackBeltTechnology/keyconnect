//! Which server events raise a system notification (desktop-client "System notifications").

use crate::tokens::{KEYCHAIN_UNREADABLE, NOT_REMEMBERED};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Asks,
    Answers,
    LoginExpiry,
    GiftAlmostGone,
    RunningLow,
}

/// Adds a notice of the panel once: the same text is not repeated, and the keychain's texts replace each other in
/// place (one matter, its latest state).
pub fn add_notice(list: &mut Vec<String>, text: &str) {
    let keychain = |t: &str| t == KEYCHAIN_UNREADABLE || t == NOT_REMEMBERED;
    match list
        .iter_mut()
        .find(|n| *n == text || (keychain(n) && keychain(text)))
    {
        Some(n) => *n = text.into(),
        None => list.push(text.into()),
    }
}

/// Mirrors `NotificationPrefs` (server defaults).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Prefs {
    pub asks: bool,
    pub answers: bool,
    pub login_expiry: bool,
    pub gift_almost_gone: bool,
    pub running_low: bool,
}

impl Default for Prefs {
    fn default() -> Self {
        Prefs {
            asks: true,
            answers: true,
            login_expiry: true,
            gift_almost_gone: false,
            running_low: true,
        }
    }
}

impl From<&crate::api::NotificationPrefs> for Prefs {
    fn from(p: &crate::api::NotificationPrefs) -> Self {
        Prefs {
            asks: p.asks.unwrap_or(true),
            answers: p.answers.unwrap_or(true),
            login_expiry: p.login_expiry.unwrap_or(true),
            gift_almost_gone: p.gift_almost_gone.unwrap_or(false),
            running_low: p.running_low.unwrap_or(true),
        }
    }
}

/// `AppEventType` name to notification kind.
pub fn kind_of(event: &str) -> Option<Kind> {
    match event {
        "ask.received" => Some(Kind::Asks),
        "ask.answered" => Some(Kind::Answers),
        "login.expiring" | "login.needed" => Some(Kind::LoginExpiry),
        "gift.almost_gone" => Some(Kind::GiftAlmostGone),
        "queue.low" | "queue.out" => Some(Kind::RunningLow),
        _ => None,
    }
}

pub fn should_notify(prefs: &Prefs, event: &str) -> bool {
    match kind_of(event) {
        Some(Kind::Asks) => prefs.asks,
        Some(Kind::Answers) => prefs.answers,
        Some(Kind::LoginExpiry) => prefs.login_expiry,
        Some(Kind::GiftAlmostGone) => prefs.gift_almost_gone,
        Some(Kind::RunningLow) => prefs.running_low,
        None => false,
    }
}

/// Title and body of a running-low notification (desktop-client "Running low notifications"):
/// `queue.low` "<N>% left this <window>" / "Ask someone in <group>?", `queue.out` "Out of tokens" /
/// "Using the group's spare tokens.". None for other events.
pub fn running_low_text(event: &str, data: &serde_json::Value) -> Option<(String, String)> {
    match event {
        "queue.low" => {
            let pct = data
                .get("left_pct")
                .and_then(serde_json::Value::as_i64)
                .unwrap_or(0);
            let window = data
                .get("window_label")
                .and_then(serde_json::Value::as_str)
                .unwrap_or("week");
            let group = data
                .get("group_name")
                .and_then(serde_json::Value::as_str)
                .unwrap_or("your group");
            Some((
                format!("{pct}% left this {window}"),
                format!("Ask someone in {group}?"),
            ))
        }
        "queue.out" => Some((
            "Out of tokens".into(),
            "Using the group's spare tokens.".into(),
        )),
        _ => None,
    }
}
