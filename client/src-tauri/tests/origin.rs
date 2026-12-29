//! easy-first-sign-in 2.1: the server address from the installer's file name (untrusted input).

use keyconnect_desktop::origin::{
    from_download_url, from_images, from_name, in_folder, quarantine_id, FORMATS,
};
use std::path::Path;
use std::time::{Duration, SystemTime};

const ALL: &[&str] = &["dmg", "exe", "zip", "AppImage", "deb"];

#[test]
fn every_installer_name_gives_the_address() {
    for (name, server) in [
        (
            "KeyConnect-0.5.0-arm64@kc.example.com.dmg",
            "https://kc.example.com",
        ),
        (
            "KeyConnect-Setup-0.5.0-x64@kc.example.com_8443.exe",
            "https://kc.example.com:8443",
        ),
        (
            "KeyConnect-0.5.0-x64-portable@kc.example.com.zip",
            "https://kc.example.com",
        ),
        (
            "KeyConnect-0.5.0-rc.1-arm64@KC.Example.com.AppImage",
            "https://kc.example.com",
        ),
        (
            "keyconnect_0.5.0_amd64@kc.example.com_8443.deb",
            "https://kc.example.com:8443",
        ),
        (
            "KeyConnect-0.5.0-x64@xn--bcher-kva.example.dmg",
            "https://xn--bcher-kva.example",
        ),
        ("KeyConnect-0.5.0-x64@10.0.0.7.dmg", "https://10.0.0.7"),
        ("KeyConnect-0.5.0-x64@kc_443.dmg", "https://kc"),
    ] {
        assert_eq!(from_name(name, ALL).as_deref(), Some(server), "{name}");
    }
}

#[test]
fn a_numbered_browser_copy_counts() {
    for copy in [" (1)", "(2)", "-1", " (12)"] {
        for (address, server) in [
            ("kc.example.com", "https://kc.example.com"),
            ("kc.example.com_8443", "https://kc.example.com:8443"),
        ] {
            let name = format!("KeyConnect-0.5.0-arm64@{address}{copy}.dmg");
            assert_eq!(from_name(&name, ALL).as_deref(), Some(server), "{name}");
        }
    }
    // A one-word host may end in a number itself.
    assert_eq!(
        from_name("KeyConnect-0.5.0-arm64@kc-2.dmg", ALL).as_deref(),
        Some("https://kc-2")
    );
}

#[test]
fn unusual_names_give_nothing() {
    for name in [
        "KeyConnect-9.9.9-x64@http,evil.exe",
        "KeyConnect-Setup-9.9.9-x64@http,evil.exe",
        "KeyConnect-Setup-9.9.9-x64@http_evil.exe",
        "KeyConnect-0.5.0-arm64@kc.example.com,8443.dmg",
        "KeyConnect-0.5.0-arm64.dmg",
        "KeyConnect-0.5.0-arm64@.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com",
        "KeyConnect-0.5.0-arm64@kc.example.com.pdf",
        "KeyConnect-0.5.0-arm64@http:__kc.example.com.dmg",
        "KeyConnect-0.5.0-arm64@http://kc.example.com.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com/login.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com\\login.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com:8443.dmg",
        "KeyConnect-0.5.0-arm64@ana:pw@evil.example.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com@evil.example.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com%2eevil.example.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com?x=1.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com#x.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com_.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com_0.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com_+443.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com_99999.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com_84_43.dmg",
        "KeyConnect-0.5.0-arm64@kc..example.com.dmg",
        "KeyConnect-0.5.0-arm64@-kc.example.com.dmg",
        "KeyConnect-0.5.0-arm64@kc example.com.dmg",
        "KeyConnect-0.5.0-arm64@kc.example.com (x).dmg",
        "KeyConnect-0.5.0-arm64@kc.ex\u{430}mple.com.dmg", // Cyrillic a
        "KeyConnect-0.5.0-arm64@kc.example.com\u{202e}moc.dmg",
        "KeyConnect-0.5.0-arm64@0x7f.1.dmg",
        "KeyConnect-0.5.0-arm64@2130706433.dmg",
        "KeyConnect-0.5.0-arm64@[::1].dmg",
        "KeyConnect-0.5.0-mips@kc.example.com.dmg",
        "KeyConnect--arm64@kc.example.com.dmg",
        "KeyConnect-Setup-0.5.0-x64@kc.example.com.dmg",
        "Invoice-0.5.0-arm64@kc.example.com.dmg",
        "@",
        "",
    ] {
        assert_eq!(from_name(name, ALL), None, "{name}");
    }
    let long = format!("KeyConnect-0.5.0-arm64@{}example.com.dmg", "a.".repeat(130));
    assert_eq!(from_name(&long, ALL), None);
}

// Only this platform's own formats count.
#[test]
fn other_platforms_installers_give_nothing() {
    let names = [
        "KeyConnect-0.5.0-arm64@kc.example.com.dmg",
        "KeyConnect-Setup-0.5.0-x64@kc.example.com.exe",
        "KeyConnect-0.5.0-x64@kc.example.com.AppImage",
    ];
    let hits: Vec<_> = names
        .iter()
        .filter(|n| from_name(n, FORMATS).is_some())
        .collect();
    assert_eq!(hits.len(), 1);
}

fn mine(host: &str) -> String {
    match FORMATS[0] {
        "dmg" => format!("KeyConnect-0.5.0-arm64@{host}.dmg"),
        "exe" => format!("KeyConnect-Setup-0.5.0-x64@{host}.exe"),
        _ => format!("keyconnect_0.5.0_amd64@{host}.deb"),
    }
}

#[test]
fn downloads_folder_newest_installer_with_an_address_wins() {
    let dir = tempfile::tempdir().unwrap();
    let put = |name: &str, age: u64| {
        let f = std::fs::File::create(dir.path().join(name)).unwrap();
        f.set_modified(SystemTime::now() - Duration::from_secs(age))
            .unwrap();
    };
    assert_eq!(in_folder(dir.path()), None);
    put(&mine("old.example.com"), 500);
    put(&mine("new.example.com"), 100);
    put(&mine("new.example.com").replace("@new.example.com", ""), 10); // from GitHub
    put(&mine("http,evil"), 5);
    put("holiday.jpg", 1);
    std::fs::create_dir(dir.path().join(mine("folder.example.com"))).unwrap();
    #[cfg(unix)]
    std::os::unix::fs::symlink("/etc/hosts", dir.path().join(mine("link.example.com"))).unwrap();
    assert_eq!(
        in_folder(dir.path()).as_deref(),
        Some("https://new.example.com")
    );
    assert_eq!(in_folder(&dir.path().join("absent")), None);
}

fn image(path: &str, mount: &str) -> String {
    format!(
        "<dict><key>image-path</key><string>{path}</string><key>system-entities</key><array>\
         <dict><key>dev-entry</key><string>/dev/disk9</string></dict>\
         <dict><key>mount-point</key><string>{mount}</string></dict></array></dict>"
    )
}

fn hdiutil(images: &[String]) -> Vec<u8> {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?><plist version=\"1.0\"><dict><key>framework</key>\
         <string>671</string><key>images</key><array>{}</array></dict></plist>",
        images.concat()
    )
    .into_bytes()
}

#[test]
fn macos_disk_image_the_app_came_from() {
    let a = image(
        "/tmp/downloads/KeyConnect-0.5.0-arm64@a.example.com.dmg",
        "/Volumes/KeyConnect",
    );
    let b = image(
        "/tmp/downloads/KeyConnect-0.5.0-arm64@b.example.com_8443 (1).dmg",
        "/Volumes/KeyConnect 1",
    );
    let other = image("/tmp/Xcode.dmg", "/Volumes/Xcode");
    let installed = Path::new("/Applications/KeyConnect.app/Contents/MacOS/keyconnect-desktop");
    let in_b = Path::new("/Volumes/KeyConnect 1/KeyConnect.app/Contents/MacOS/keyconnect-desktop");
    let both = hdiutil(&[a.clone(), other.clone(), b.clone()]);
    assert_eq!(
        from_images(&both, in_b).as_deref(),
        Some("https://b.example.com:8443")
    );
    // Copied to Applications: the mounted image, unless images of two servers are mounted.
    assert_eq!(from_images(&both, installed), None);
    assert_eq!(
        from_images(&hdiutil(&[other.clone(), a]), installed).as_deref(),
        Some("https://a.example.com")
    );
    assert_eq!(from_images(&hdiutil(&[other]), installed), None);
    assert_eq!(from_images(&hdiutil(&[]), installed), None);
    assert_eq!(from_images(b"hdiutil: failed", installed), None);
}

#[test]
fn macos_recorded_download() {
    let id = "0C9A1C1B-6C2E-4B0B-9C55-1F2E3D4C5B6A";
    assert_eq!(
        quarantine_id(&format!("0083;65f0c0de;Safari;{id}\n")),
        Some(id)
    );
    for bad in [
        "",
        "0083;65f0c0de;Safari;",
        "0083;1;x;' or 1=1 --",
        "0083;65f0c0de;Safari;0C9A1C1B-6C2E-4B0B-9C55-1F2E3D4C5B6'",
    ] {
        assert_eq!(quarantine_id(bad), None, "{bad}");
    }
    assert_eq!(
        from_download_url(
            "https://kc.example.com:8443/downloads/0.5.0/KeyConnect-0.5.0-arm64.dmg?expires=1&sig=x\n"
        )
        .as_deref(),
        Some("https://kc.example.com:8443")
    );
    for other in [
        "https://github.com/acme/keyconnect/releases/download/v0.5.0/KeyConnect-0.5.0-arm64.dmg",
        "https://files.example.com/downloads/KeyConnect-0.5.0-arm64.dmg",
        "https://files.example.com/downloads/0.5.0/Other.dmg",
        "http://kc.example.com/downloads/0.5.0/KeyConnect-0.5.0-arm64.dmg",
        "https://ana:pw@kc.example.com/downloads/0.5.0/KeyConnect-0.5.0-arm64.dmg",
        "",
    ] {
        assert_eq!(from_download_url(other), None, "{other}");
    }
}

// 2.4: the real `hdiutil` with a small image named like the website's download.
#[cfg(target_os = "macos")]
#[test]
fn macos_real_disk_image() {
    use std::process::Command;
    let dir = tempfile::tempdir().unwrap();
    let hdiutil = |args: &[&str]| {
        let out = Command::new("/usr/bin/hdiutil")
            .args(args)
            .output()
            .unwrap();
        assert!(out.status.success(), "{args:?}: {out:?}");
        out.stdout
    };
    let content = dir.path().join("content");
    let mount = dir.path().canonicalize().unwrap().join("mount");
    std::fs::create_dir_all(&content).unwrap();
    std::fs::write(content.join("readme.txt"), "x").unwrap();
    let dmg = dir.path().join("KeyConnect-0.0.0-arm64@kc.example.com.dmg");
    let (dmg, mount_s) = (dmg.to_str().unwrap(), mount.to_str().unwrap());
    hdiutil(&[
        "create",
        "-quiet",
        "-size",
        "1m",
        "-fs",
        "HFS+",
        "-srcfolder",
        content.to_str().unwrap(),
        dmg,
    ]);
    hdiutil(&[
        "attach",
        "-quiet",
        "-nobrowse",
        "-readonly",
        "-mountpoint",
        mount_s,
        dmg,
    ]);
    let info = hdiutil(&["info", "-plist"]);
    let from = from_images(
        &info,
        &mount.join("KeyConnect.app/Contents/MacOS/keyconnect-desktop"),
    );
    let found = keyconnect_desktop::origin::find(None); // the whole lookup, as the installed app runs it
    hdiutil(&["detach", "-quiet", "-force", mount_s]);
    assert_eq!(found.as_deref(), Some("https://kc.example.com"));
    assert_eq!(from.as_deref(), Some("https://kc.example.com"));

    // No image left: the download macOS recorded for the .app bundle this program runs from (own HOME, own record).
    let home = dir.path().join("home");
    let app = dir.path().join("Test.app");
    let exe = app.join("Contents/MacOS/keyconnect-desktop");
    let db = home.join("Library/Preferences/com.apple.LaunchServices.QuarantineEventsV2");
    std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
    std::fs::create_dir_all(db.parent().unwrap()).unwrap();
    std::fs::copy(std::env::current_exe().unwrap(), &exe).unwrap();
    let id = "0C9A1C1B-6C2E-4B0B-9C55-1F2E3D4C5B6A";
    let run = |program: &str, args: &[&str]| {
        assert!(Command::new(program).args(args).status().unwrap().success());
    };
    run("/usr/bin/sqlite3", &[db.to_str().unwrap(), &format!(
        "create table LSQuarantineEvent (LSQuarantineEventIdentifier text, LSQuarantineDataURLString text); \
         insert into LSQuarantineEvent values ('{id}', 'https://dl.example.com:8443/downloads/0.5.0/KeyConnect-0.5.0-arm64.dmg?expires=1&sig=x')"
    )]);
    // Marked only once it runs ("ready"): macOS would ask the person before starting a quarantined program.
    let mut child = Command::new(&exe)
        .args([
            "--exact",
            "print_what_this_program_finds",
            "--ignored",
            "--nocapture",
        ])
        .env("HOME", &home)
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let mut lines = std::io::BufRead::lines(std::io::BufReader::new(child.stdout.take().unwrap()))
        .map(Result::unwrap);
    assert!(lines.any(|l| l.contains("ready")));
    let mark = format!("0083;65f0c0de;Safari;{id}");
    run(
        "/usr/bin/xattr",
        &["-w", "com.apple.quarantine", &mark, app.to_str().unwrap()],
    );
    std::io::Write::write_all(&mut child.stdin.take().unwrap(), b"go\n").unwrap();
    let found = lines.find(|l| l.contains("found:")).unwrap();
    child.wait().unwrap();
    assert!(
        found.contains("Some(\"https://dl.example.com:8443\")"),
        "{found}"
    );
}

#[cfg(target_os = "macos")]
#[test]
#[ignore = "started by macos_real_disk_image from a .app bundle"]
fn print_what_this_program_finds() {
    println!("ready");
    std::io::stdin().read_line(&mut String::new()).unwrap();
    println!("found: {:?}", keyconnect_desktop::origin::find(None));
}
