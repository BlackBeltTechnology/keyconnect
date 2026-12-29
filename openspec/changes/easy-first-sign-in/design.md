# Design

## D1. The address travels in the installer's file name
- `<release name without extension>@<host>[,<port>].<ext>`, for example `keyconnect_0.5.0_amd64@kc.example.com,8443.deb`. Host and
  port come from `settings.origin`, never from the request. `,` because `:` is not allowed in Windows file names. An http
  origin (test stacks) adds nothing.
- `/api/web/downloads` returns that name as `file_name`, and `/downloads/...` sends it in Content-Disposition. Paths, signatures of the
  URL, `/updates/*` and `SHA256SUMS` keep the release names. Server bundles keep their names.
- **Rejected:** building or patching an installer per server (breaks code signatures and the generic-installer rule); a pairing code
  typed by the person; asking a central service.

## D2. The app finds the name on first start
Only while no server is known (`settings` has no account, no used server) and no link or test address is given. First hit wins:
1. Linux AppImage: the file name of `$APPIMAGE`.
2. macOS: the image path of the mounted disk image the app was started from or copied from (`hdiutil info -plist`), then the download
   address macOS itself recorded for this app (quarantine event database), read only.
3. Windows and Linux: the newest matching file in the Downloads folder (not on macOS, where that asks for permission).
Browser copies such as `name (1).dmg` count. The result is a suggestion: normalised with `address::normalise` (https only) and
checked with `/api/public/config` like a typed address. Anything unusual means "no suggestion", never an error.

## D3. One screen, one click
First start with a suggestion: "Sign in to KeyConnect", the host in plain sight, **Sign in**, and **Use another server**. The click opens
the browser; after sign-in the app is connected. The browser never opens by itself: a planted file in Downloads must not be able to
send someone to a sign-in page they did not ask for.

## D4. Passkey right after sign-up
Keycloak asks for the password again because the registration flow records no sign-in level. If a realm-only change (flows, no custom
Java) makes the offer work without asking again, use it; else the offer stays at the next password sign-in. "Not now" always works.
