//! Server address from the installer's file name (desktop-client "Generic installer, server from the user"):
//! the website offers `KeyConnect-0.5.0-arm64@kc.example.com,8443.dmg`. File names are untrusted input: the address
//! is only a suggestion the view shows before anything is contacted, and anything unusual is no suggestion.

use crate::address;
use std::path::{Path, PathBuf};
use std::time::SystemTime;
use url::Url;

/// Installer formats that can have brought the app to this platform.
pub const FORMATS: &[&str] = if cfg!(target_os = "macos") {
    &["dmg"]
} else if cfg!(target_os = "windows") {
    &["exe", "zip"]
} else {
    &["deb", "AppImage"]
};

/// `https://host[:port]` of an installer name with an address, for one of `formats`; else `None`.
pub fn from_name(name: &str, formats: &[&str]) -> Option<String> {
    let (stem, ext) = name.rsplit_once('.')?;
    if !formats.contains(&ext) {
        return None;
    }
    let (release, address) = stem.split_once('@')?;
    if !is_release(release, ext) {
        return None;
    }
    suggested(without_copy_mark(address))
}

/// `KeyConnect-0.5.0-arm64` + `dmg`: the release's own name (server/api `routes/releases.py`).
fn is_release(stem: &str, ext: &str) -> bool {
    let (prefix, suffixes): (_, &[&str]) = match ext {
        "exe" => ("KeyConnect-Setup-", &["-x64", "-arm64"]),
        "zip" => ("KeyConnect-", &["-x64-portable", "-arm64-portable"]),
        "deb" => ("keyconnect_", &["_amd64", "_arm64"]),
        _ => ("KeyConnect-", &["-x64", "-arm64"]),
    };
    let version = stem
        .strip_prefix(prefix)
        .and_then(|s| suffixes.iter().find_map(|x| s.strip_suffix(x)));
    version.is_some_and(|v| {
        v.starts_with(|c: char| c.is_ascii_digit())
            && v.chars()
                .all(|c| c.is_ascii_alphanumeric() || ".+-".contains(c))
    })
}

/// Browsers number a second download: `… (1)` (Chrome, Edge), `…(1)` (Firefox), `…-1` (Safari). A top-level domain
/// or port never ends in `-<number>`, so only a one-word host keeps its own.
fn without_copy_mark(address: &str) -> &str {
    let number = |n: &str| (1..=3).contains(&n.len()) && n.bytes().all(|b| b.is_ascii_digit());
    if let Some((a, n)) = address.strip_suffix(')').and_then(|a| a.rsplit_once('(')) {
        if number(n) {
            return a.strip_suffix(' ').unwrap_or(a);
        }
    }
    match address.rsplit_once('-') {
        Some((a, n)) if number(n) && a.contains(['.', ',']) => a,
        _ => address,
    }
}

/// `host[,port]` -> `https://host[:port]`: a plain host name only, and the URL parser must read the same host (it
/// would turn `0x7f.1` into an IP address).
fn suggested(address: &str) -> Option<String> {
    let (host, port) = match address.split_once(',') {
        Some((h, p)) => (h, Some(p)),
        None => (address, None),
    };
    let label = |l: &str| {
        (1..=63).contains(&l.len())
            && l.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
            && !l.starts_with('-')
            && !l.ends_with('-')
    };
    if host.len() > 253 || !host.split('.').all(label) {
        return None;
    }
    let typed = match port {
        Some(p) if p.bytes().all(|b| b.is_ascii_digit()) && p.parse::<u16>().ok()? > 0 => {
            format!("{host}:{p}")
        }
        Some(_) => return None,
        None => host.to_string(),
    };
    address::normalise(&typed)
        .ok()
        .filter(|server| address::host(server) == host.to_ascii_lowercase())
}

/// Newest installer with an address in a folder listing (name, modified).
pub fn newest(files: impl IntoIterator<Item = (String, SystemTime)>) -> Option<String> {
    files
        .into_iter()
        .filter_map(|(name, at)| from_name(&name, FORMATS).map(|server| (at, server)))
        .max()
        .map(|(_, server)| server)
}

/// `hdiutil info -plist`: the disk image `exe` runs from, else the one address among the mounted images (the app was
/// copied out of it). Images of two servers: no suggestion.
pub fn from_images(plist: &[u8], exe: &Path) -> Option<String> {
    let info = plist::Value::from_reader(std::io::Cursor::new(plist)).ok()?;
    let mut found = Vec::new();
    for image in info.as_dictionary()?.get("images")?.as_array()? {
        let Some(image) = image.as_dictionary() else {
            continue;
        };
        let server = image
            .get("image-path")
            .and_then(|p| p.as_string())
            .and_then(|p| Path::new(p).file_name()?.to_str())
            .and_then(|n| from_name(n, &["dmg"]));
        let Some(server) = server else { continue };
        let mounts = image.get("system-entities").and_then(|e| e.as_array());
        let runs_here = mounts.into_iter().flatten().any(|e| {
            e.as_dictionary()
                .and_then(|e| e.get("mount-point")?.as_string())
                .is_some_and(|m| exe.starts_with(m))
        });
        if runs_here {
            return Some(server);
        }
        found.push(server);
    }
    found.dedup();
    match found.as_slice() {
        [one] => Some(one.clone()),
        _ => None,
    }
}

/// Event id in a `com.apple.quarantine` attribute (`0083;65f0c0de;Safari;<UUID>`).
pub fn quarantine_id(attribute: &str) -> Option<&str> {
    let id = attribute.trim().split(';').nth(3)?;
    (id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')).then_some(id)
}

/// The address macOS recorded for the download: only a KeyConnect server's own installer link
/// (`https://<server>/downloads/<version>/<installer>`), never GitHub's or a company file share's.
pub fn from_download_url(url: &str) -> Option<String> {
    let url = Url::parse(url.trim()).ok()?;
    let path: Vec<&str> = url.path_segments()?.collect();
    let ["downloads", _, file] = path.as_slice() else {
        return None;
    };
    if !is_release(file.strip_suffix(".dmg")?, "dmg") {
        return None;
    }
    address::origin(&url).ok()
}

/// Looks the address up on this computer (blocking). Only for an app that knows no server yet.
pub fn find(downloads: Option<PathBuf>) -> Option<String> {
    #[cfg(target_os = "macos")]
    {
        let _ = downloads; // macOS asks for permission before an app may list Downloads
        mac::find()
    }
    #[cfg(not(target_os = "macos"))]
    {
        let image = std::env::var_os("APPIMAGE").map(PathBuf::from);
        image
            .as_deref()
            .and_then(|p| from_name(p.file_name()?.to_str()?, FORMATS))
            .or_else(|| in_folder(&downloads?))
    }
}

/// Newest installer with an address among the regular files of `folder`.
pub fn in_folder(folder: &Path) -> Option<String> {
    let files = std::fs::read_dir(folder).ok()?.flatten().filter_map(|e| {
        let name = e.file_name().into_string().ok()?;
        from_name(&name, FORMATS)?;
        let meta = e.metadata().ok()?; // not followed when it is a link
        meta.is_file()
            .then(|| Some((name, meta.modified().ok()?)))?
    });
    newest(files)
}

#[cfg(target_os = "macos")]
mod mac {
    use std::path::Path;
    use std::process::Command;

    fn run(program: &str, args: &[&str]) -> Option<Vec<u8>> {
        let out = Command::new(program).args(args).output().ok()?;
        out.status.success().then_some(out.stdout)
    }

    pub fn find() -> Option<String> {
        let exe = std::env::current_exe().ok()?;
        run("/usr/bin/hdiutil", &["info", "-plist"])
            .and_then(|plist| super::from_images(&plist, &exe))
            .or_else(|| recorded(&exe))
    }

    /// The quarantine record of the .app bundle, read only.
    fn recorded(exe: &Path) -> Option<String> {
        let bundle = exe
            .ancestors()
            .find(|p| p.extension().is_some_and(|e| e == "app"))?;
        let attribute = run(
            "/usr/bin/xattr",
            &["-p", "com.apple.quarantine", bundle.to_str()?],
        )?;
        let attribute = String::from_utf8(attribute).ok()?;
        let id = super::quarantine_id(&attribute)?; // hex and dashes only: safe inside the query
        let db = Path::new(&std::env::var_os("HOME")?)
            .join("Library/Preferences/com.apple.LaunchServices.QuarantineEventsV2");
        let query = format!(
            "select LSQuarantineDataURLString from LSQuarantineEvent where LSQuarantineEventIdentifier='{id}'"
        );
        let url = run("/usr/bin/sqlite3", &["-readonly", db.to_str()?, &query])?;
        super::from_download_url(std::str::from_utf8(&url).ok()?)
    }
}
