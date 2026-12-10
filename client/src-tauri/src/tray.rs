//! Tray menu model (desktop-client "Tray menu"; spike 2.15: on Linux the menu carries every popover action).

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Item {
    pub id: &'static str,
    pub label: String,
    /// Web client page opened in the default browser.
    pub url: Option<String>,
    /// Separator before this item.
    pub separator_before: bool,
    /// Clickable (gate-tray-menu-before-setup: app items wait for setup and sign-in, web items for a server).
    pub enabled: bool,
}

fn item(
    id: &'static str,
    label: impl Into<String>,
    url: Option<String>,
    sep: bool,
    enabled: bool,
) -> Item {
    Item {
        id,
        label: label.into(),
        url,
        separator_before: sep,
        enabled,
    }
}

/// `ready`: setup finished and signed in (not `status.setup`). `server`: the stored server, if any.
pub fn menu(server: Option<&str>, waiting_asks: usize, linux: bool, ready: bool) -> Vec<Item> {
    let asks = if waiting_asks > 0 {
        format!("People asking you ({waiting_asks})")
    } else {
        "People asking you".into()
    };
    let web = |page: &str| server.map(|s| format!("{s}/{page}"));
    let has_server = server.is_some();
    let mut m = Vec::with_capacity(8);
    if linux {
        m.push(item("open", "Open KeyConnect", None, false, true));
    }
    m.extend([
        item("asks", asks, None, false, ready),
        item("ask", "Ask for tokens…", None, false, ready),
        item("connect", "Connect an account…", None, false, ready),
        item("metrics", "Open metrics", web("metrics"), true, has_server),
        item(
            "api-access",
            "API access",
            web("api-access"),
            false,
            has_server,
        ),
        item("settings", "Settings…", None, true, ready),
        item("quit", "Quit KeyConnect", None, false, true),
    ]);
    m
}

/// Tray tooltip: waiting asks, or that sign-in is needed (a login start opens no popover; desktop-keep-login).
pub fn tooltip(waiting: usize, signed_out: bool) -> String {
    if signed_out {
        "KeyConnect: sign in needed".into()
    } else if waiting > 0 {
        format!("KeyConnect: {waiting} waiting")
    } else {
        "KeyConnect".into()
    }
}
