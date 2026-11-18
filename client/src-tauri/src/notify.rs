//! Which server events raise a system notification (desktop-client "System notifications").

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Asks,
    Answers,
    LoginExpiry,
    GiftAlmostGone,
}

/// Mirrors `NotificationPrefs` (server defaults).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Prefs {
    pub asks: bool,
    pub answers: bool,
    pub login_expiry: bool,
    pub gift_almost_gone: bool,
}

impl Default for Prefs {
    fn default() -> Self {
        Prefs {
            asks: true,
            answers: true,
            login_expiry: true,
            gift_almost_gone: false,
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
        _ => None,
    }
}

pub fn should_notify(prefs: &Prefs, event: &str) -> bool {
    match kind_of(event) {
        Some(Kind::Asks) => prefs.asks,
        Some(Kind::Answers) => prefs.answers,
        Some(Kind::LoginExpiry) => prefs.login_expiry,
        Some(Kind::GiftAlmostGone) => prefs.gift_almost_gone,
        None => false,
    }
}
