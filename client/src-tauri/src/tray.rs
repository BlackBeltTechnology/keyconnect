//! Tray menu model (desktop-client "Tray menu"; spike 2.15: on Linux the menu carries every popover action).

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Item {
    pub id: &'static str,
    pub label: String,
    /// Web client page opened in the default browser.
    pub url: Option<String>,
    /// Separator before this item.
    pub separator_before: bool,
}

fn item(id: &'static str, label: impl Into<String>, url: Option<String>, sep: bool) -> Item {
    Item {
        id,
        label: label.into(),
        url,
        separator_before: sep,
    }
}

pub fn menu(server: &str, waiting_asks: usize, linux: bool) -> Vec<Item> {
    let asks = if waiting_asks > 0 {
        format!("People asking you ({waiting_asks})")
    } else {
        "People asking you".into()
    };
    let mut m = Vec::with_capacity(8);
    if linux {
        m.push(item("open", "Open KeyConnect", None, false));
    }
    m.extend([
        item("asks", asks, None, false),
        item("ask", "Ask for tokens…", None, false),
        item("connect", "Connect an account…", None, false),
        item(
            "metrics",
            "Open metrics",
            Some(format!("{server}/metrics")),
            true,
        ),
        item(
            "api-access",
            "API access",
            Some(format!("{server}/api-access")),
            false,
        ),
        item("settings", "Settings…", None, true),
        item("quit", "Quit KeyConnect", None, false),
    ]);
    m
}
