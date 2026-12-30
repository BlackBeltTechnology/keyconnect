# Desktop release checklist

Signed off per release candidate before the release workflow publishes (desktop-client "Desktop verification
split"). CI (`.github/workflows/_desktop-build.yml`) covers build, signing, the binary scan, the startup smoke
(`scripts/startup-smoke.sh`) and the package checks (macOS codesign + minimum macOS + launch from the DMG; Linux
AppImage and .deb on Ubuntu 22.04; Windows NSIS install, branding, launch, uninstall and upgrade) on every platform;
the checks below need a person on each OS. Test both macOS DMGs (Apple silicon, Intel), the Windows Setup.exe and
the portable .zip; an unsigned release candidate needs `xattr -dr com.apple.quarantine /Applications/KeyConnect.app` (macOS 15+; or Privacy & Security > Open Anyway) and "Run anyway" (SmartScreen). Use the release candidate's own installers.

How to release: `git tag vX.Y.Z <commit on develop> && git push origin vX.Y.Z` is the whole release; no manual
version bump. The release workflow stamps the version files and CHANGELOG, commits, updates master and develop,
moves the tag to that commit and builds it (docs/deploy.md "How to release"). This checklist is the
`desktop-checklist` approval in that run. Rehearse first with a dry run:
`gh workflow run release.yml --ref develop -f dry_run=true -f version=X.Y.Z`.

Record per OS: tester, build (version + platform), pass/fail and a note for every fail. Approve the
`desktop-checklist` environment in the release run only when every row passes on macOS, Windows and Linux.

| # | Check (task) | macOS | Windows | Linux |
|---|---|---|---|---|
| 1 | Background tray app (12.55): turn Open at login on, reboot, have someone create 2 asks, click the tray icon. Tray icon only (no dock or taskbar window), the indicator shows 2, the popover opens on click (Linux: tray menu, Open KeyConnect). | | | |
| 2 | System notifications (12.61): on an ask notification click "Yes, give 10%"; where the OS shows no buttons, click the notification. Buttons shown where supported and the answer arrives; otherwise the click opens the popover on the Asks tab. | | | |
| 3 | Screens not drawn in the mockup (12.64): port busy, .deb update message, version mismatch, weekly budget and fee fields, "Usage unknown, shared use paused", ask-limit messages, "Paused by an admin", device label field. Compare with `openspec/changes/archive/2026-11-20-build-keyconnect-gateway/mockups/app`: existing components and tokens only. (One OS is enough.) | | | |
| 4 | Popover look per platform (12.79), in light and dark. macOS: the menu bar shows the key as a template icon (light on a dark menu bar); clicking it opens a native popover under the icon with its arrow on the icon, system material, shadow and open animation; clicking elsewhere closes it, a browser sign-in keeps it open. Windows 11: colour key in the tray; the flyout opens at the tray icon, fully off the taskbar (try the taskbar at the bottom and, on Windows 10, at the top, left and right), rounded corners, Mica backdrop showing the wallpaper tint, short slide up; Escape and a click elsewhere close it. Windows 10: same place, opaque background, square corners are acceptable. Ubuntu GNOME with the AppIndicator extension, X11 and Wayland sessions: tray menu, Open KeyConnect (and the menu's screen items) opens a rounded panel with a shadow under the KeyConnect icon, just under the top bar, inside the screen also for the rightmost icon, and on the monitor of the clicked top bar with two monitors (issue #3; attach screenshots for X11 and Wayland); a `keyconnect://` link or a second start opens it at the top right (Wayland: through XWayland, `GDK_BACKEND=x11` set by the app; if the panel lands away from the icon on Wayland, file it: the XWayland pointer may be stale over GNOME's menu; a session without XWayland opens it centred); Escape and a click on another window close it. Other Linux desktops: a normal window as before. | | | |
| 5 | Accounts (desktop-remember-servers): sign in, Settings > Add account as a second person on the same server, then Add account > Other server on a second server; switch between the three rows (no browser after the first sign-in of each); quit and start again (the active account resumes); Sign out removes only the active row; an "Open in app" link for the other server asks "Switch to <host>?" with its account. After updating from the previous release the signed-in account stays signed in. | | | |
| 6 | Linux sign-in and links (issue #3). Ubuntu 24.04 GNOME `.deb`: sign in through Firefox; the app finishes signing in, the token is in gnome-keyring (`secret-tool search service com.keyconnect.desktop`), no panic in `journalctl`; with the keyring locked or absent the notice "Sign-in cannot be remembered" shows instead of a hang. `grep Exec /usr/share/applications/keyconnect-desktop.desktop` ends in `%u`; `xdg-open "keyconnect://open?server=https://kc.example.com"` brings the app up with the connect prompt. AppImage: the desktop entry the AppImage integrates also has `%u` (else file it). After a sign-in that failed on 0.4.0, the next start leaves no `pending_revokes` in the settings file. | n/a | n/a | |
