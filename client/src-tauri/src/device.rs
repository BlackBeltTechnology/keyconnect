//! Device label sent at sign-in (desktop-client "Device label at sign-in", gap answer G54).

pub const MAX_CHARS: usize = 64;

#[derive(Debug, PartialEq, Eq)]
pub struct TooLong;

/// Settings field: up to 64 characters; empty is allowed and falls back to the OS name.
pub fn validate_label(label: &str) -> Result<(), TooLong> {
    if label.chars().count() > MAX_CHARS {
        Err(TooLong)
    } else {
        Ok(())
    }
}

/// The label sent at the next sign-in: the Settings value, else the OS computer name (cut to 64 characters).
pub fn effective_label(setting: Option<&str>, os_name: &str) -> String {
    match setting.filter(|l| !l.trim().is_empty()) {
        Some(l) => l.chars().take(MAX_CHARS).collect(),
        None => {
            let name: String = os_name.chars().take(MAX_CHARS).collect();
            if name.trim().is_empty() {
                "KeyConnect desktop".into()
            } else {
                name
            }
        }
    }
}

/// The computer name the OS shows to the user (macOS "Computer Name", Windows/Linux pretty host name).
pub fn os_name() -> String {
    whoami::devicename()
}
