//! Update decisions (desktop-client "App self-update", "No downgrade through the updater").

use semver::Version;

pub const DEB_RPM_NOTICE: &str = "Update available, download from the Desktop app page";

#[derive(Debug, PartialEq, Eq)]
pub enum Decision {
    Install,
    Nothing,
    Refuse,
}

/// Numeric (semver) compare of installed and offered versions.
pub fn evaluate(installed: &str, offered: &str) -> Decision {
    match (Version::parse(installed), Version::parse(offered)) {
        (Ok(i), Ok(o)) if o > i => Decision::Install,
        (Ok(i), Ok(o)) if o == i => Decision::Nothing,
        _ => Decision::Refuse,
    }
}

/// Tauri `bundle_type`: .deb and .rpm installs never self-update.
pub fn self_update(bundle: &str) -> bool {
    !matches!(bundle, "deb" | "rpm")
}
