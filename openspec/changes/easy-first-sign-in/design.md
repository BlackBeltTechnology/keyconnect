# Design

## D1. The address travels in the installer's file name
- `<release name without extension>@<host>[_<port>].<ext>`, for example `keyconnect_0.5.0_amd64@kc.example.com_8443.deb`. Host and
  port come from `settings.origin`, never from the request. `_` because `:` is not allowed in Windows file names, host names
  have no `_`, and an AppImage with a `,` in its name does not start (`fuse: unknown option`, found on Ubuntu 24.04). An http
  origin (test stacks) and a host that is no plain DNS name (IPv6) add nothing.
- `/api/web/downloads` returns that name as `file_name`, and `/downloads/...` sends it in Content-Disposition (also for the `.asc`). Paths, signatures of the
  URL, `/updates/*` and `SHA256SUMS` keep the release names. Server bundles keep their names.
- **Rejected:** building or patching an installer per server (breaks code signatures and the generic-installer rule); a pairing code
  typed by the person; asking a central service.

## D2. The app finds the name on first start
Only while no server is known (`settings` has no account, no used server) and no link or test address is given. First hit wins:
1. Linux AppImage: the file name of `$APPIMAGE`.
2. macOS: the image path of the mounted disk image the app was started from or copied from (`hdiutil info -plist`), then the download
   address macOS itself recorded for this app (quarantine event database), read only.
3. Windows and Linux: the newest matching file in the Downloads folder (not on macOS, where that asks for permission).
Browser copies count: `name (1).dmg`, `name(1).dmg`, `name-1.dmg`. Only the release's own names with this platform's extension
match; the host is letters, digits, `-` and `.`, and the URL parser must read the same host (no `0x7f.1`). Two mounted images of
different servers, links and folders count as nothing. The result is a suggestion, normalised with `address::normalise` (https only).
It is checked with `/api/public/config` **after the click**, like a typed address: a planted file must not make the app contact a
host on its own. Anything unusual means "no suggestion", never an error.

## D3. One screen, one click
First start with a suggestion: "Sign in to KeyConnect", the host in plain sight, **Sign in**, and **Other server** (one name everywhere). The click opens
the browser; after sign-in the app is connected. The browser never opens by itself: a planted file in Downloads must not be able to
send someone to a sign-in page they did not ask for. The sign-in reuses the browser's session, so someone who just downloaded the
app is usually not asked for a password again.

A live session means setup is done (`Settings::signed_in`, called when a connection is attached). The Notifications and Background
steps are gone from the wizard: they were questions with good defaults, and both are in Settings. "Connect to <host>?" starts the
sign-in directly. **Open at login** stays off until the person turns it on; the app does not switch it on silently.

## D4. Passkey right after sign-up
Keycloak asked for the password again because its registration flow records no sign-in level. Realm-only fix, no custom Java:
- The realm's `registrationFlow` is `keyconnect registration`: the same form and steps as Keycloak's (create user, password, both
  required), then a conditional sub-flow with `conditional-level-of-authentication` level 1 and the same max age as the sign-in.
  Keycloak writes that level to the session, so "Add a passkey" (which asks for level 1 while the user has no second check) runs at once.
- `realm-sync` brings the flow to existing installs. Steps an admin enabled in the built-in `registration` flow (reCAPTCHA, terms)
  no longer apply.
- Only level 1: a sign-up that asks for level 2 (`acr_values=mfa`) ends with `acr` `pwd`, and the same session is then sent to the
  authenticator app setup. The admin gate is unchanged.
- The API offers the passkey on the first sign-in too. Someone who has a passkey or an authenticator app gets no offer: Keycloak asks
  for level 2 before it looks at `skip_if_exists`, so a passkey sign-in was asked for the passkey twice.
- A sign-up is now a full sign-in: a person suspended right after it sees "Your access is suspended" without typing the password.
- Profile labels are plain text ("First name"), not `${firstName}`: `realm-sync` resolves every `${...}` and stops at an unknown one.
Evidence (Keycloak 26.8.2, slot stack): `tests/e2e/signup-passkey.spec.ts`, `tests/integration/test_sync_realm.py`.
"Not now" always works.
- **Once in 30 days:** redis-kc key `kc:api:passkeyoffered:{user_id}` (`SET NX EX`), set when the offer is made. Not a cookie: a cookie
  is per browser, is gone in a private window and would hide the offer from the next person at a shared computer. Not a database
  column: it needs a migration, and losing the key costs one early offer.
- **Name:** the theme's script submits "<browser> on <system>, <date, time>". The time is needed: Keycloak refuses a second passkey
  with the same name. "Sign out from other devices" is gone from the passkey page for everyone (the theme cannot tell a new person
  apart); unchecked was the default, so nothing is signed out silently. Security-key and password pages keep it.

## D5. The panel is where the person looks (issue #4)
On GNOME the first start opened the panel at the top left. The window was asked for its monitor and size before it was ever shown:
GTK then knows no monitor and reports a wrong size, and the window manager places the window anew each time it is shown. Now the top right comes from
the primary monitor and the window's configured size, and the position is set again right after showing.

## D6. First page after joining
`/join` knows that this tab signed up and that the person had no home group; only then it opens `/download?welcome`, where one alert
line names the group and the next step. Everyone else lands on Usage as before.

## D7. One browser, two people
**Found** (Keycloak 26.8.2, `tests/e2e/person-switch.spec.ts`): when Nora signs in through the desktop app in Ben's browser, Keycloak deletes
Ben's browser session without telling the website. Ben's website session then ends at its next token renewal (within 5 minutes), the page
went to sign in, Keycloak answered silently for Nora, and the website was Nora's without a word. A page still showing Ben could not act as
her (its CSRF token belongs to Ben's session), but its quiet refresh took over her name and her token within 60 s, and "Add a passkey" could
have opened Nora's registration for Ben.
- `/api/web/auth/login` reads whose session the browser's cookie names, also an ended one, and keeps it in the server-side sign-in record.
  The callback compares it. Another person **and** a silent answer (`auth_time` before this sign-in started): `prompt=login`, no session.
  Someone who typed their password chose to be there. Signing out clears the cookie, so the next person is not asked twice.
- "Add a passkey" makes a plain sign-in first (silent as a rule), then the registration: one more redirect, no guess who is there.
- The page compares `user_id` on every `me`; another person's stops the page. Its CSRF token is not replaced.
- **Not possible:** keeping Ben's website session alive. Keycloak has ended it, and sessions end with Keycloak (web-security).

## D8. "Open in app" says when it is somebody else's app
`who` = first 12 hex digits of SHA-256(`<server>|<user id>`). User ids are random UUIDs, so the code cannot be guessed back, names nobody and
differs per server. The app compares it with its own accounts and shows nothing from the link itself. A forged code can only make the app
ask. **Rejected:** name or email in the link (kept in the browser's and the system's history); always showing a prompt.

## D9. Why a server cannot be used
reqwest has no error kinds for DNS and certificates, so `config::Why::of_network` reads the text of the causes, without the address in it.
An unknown text means "does not answer". No detail of the certificate is shown.

## D10. The browser page waits for the app
The Keycloak redirect is held open like the provider sign-ins: the page answers after the code exchange and `/api/app/me`; past 20 s it says
"Finishing in KeyConnect…". A keychain write that fails after that does not change the page: the person is signed in, the app shows the notice.

## D11. The app opens when a person starts it
Any start without `--background` opens the panel. The restart after an update is marked by an environment variable and stays quiet.

## D12. The panel survives its web process
WebKitGTK, WKWebView and WebView2 draw the panel in a process of their own. When it ends, the window keeps its last picture and nothing
answers. The app listens for that (`web-process-terminated`, `webViewWebContentProcessDidTerminate`, `ProcessFailed` with an exited render
process) and loads the panel again, at most 3 times a minute (`keepalive::may_reload`), with one line on stderr each time. macOS: this
replaces Tauri's own reload, which has no limit and no log line. Every opening of the panel also asks the page for an answer; without one in
5 seconds the page is loaded again (Linux: after ending a stuck process). The view keeps nothing the app needs: it reads its state from the
app when it loads.

## D13. The keychain opens during a sign-in
The app kept retrying and reconnected, but the view ignored that while it waited for the browser, and Cancel then showed the setup's
Sign in step. Now the reconnected account shows at once. The page in the browser stays usable; its later failure is not shown.
