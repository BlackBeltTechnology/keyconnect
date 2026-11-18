# Desktop release checklist

Signed off per release candidate before the release workflow publishes (desktop-client "Desktop verification
split"). CI covers build, signing, the binary scan and the startup smoke (`scripts/startup-smoke.sh`) on every
platform; the checks below need a person on each OS. Use the release candidate's own installers.

Record per OS: tester, build (version + platform), pass/fail and a note for every fail. Approve the
`desktop-checklist` environment in the release run only when every row passes on macOS, Windows and Linux.

| # | Check (task) | macOS | Windows | Linux |
|---|---|---|---|---|
| 1 | Background tray app (12.55): turn Open at login on, reboot, have someone create 2 asks, click the tray icon. Tray icon only (no dock or taskbar window), the indicator shows 2, the popover opens on click (Linux: tray menu, Open KeyConnect). | | | |
| 2 | System notifications (12.61): on an ask notification click "Yes, give 10%"; where the OS shows no buttons, click the notification. Buttons shown where supported and the answer arrives; otherwise the click opens the popover on the Asks tab. | | | |
| 3 | Screens not drawn in the mockup (12.64): port busy, .deb/.rpm update message, version mismatch, weekly budget and fee fields, "Usage unknown, shared use paused", ask-limit messages, "Paused by an admin", device label field. Compare with `openspec/changes/build-keyconnect-gateway/mockups/app`: existing components and tokens only. (One OS is enough.) | | | |
