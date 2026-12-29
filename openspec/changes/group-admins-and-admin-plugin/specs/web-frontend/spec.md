# Spec Delta

## MODIFIED Requirements

### Requirement: Sidebar navigation with an admin link
The sidebar SHALL show the KeyConnect brand, API access, Desktop app, a "Metrics" section with Overview, Cost and tokens, Performance, Reliability, Accounts and People, and the user's name with role (Administrator, Group admin or Member) and a Sign out button. Group admins SHALL also get a "My group" section with Members, Spare order, Sharing and Audit. Admins SHALL also get an "Admin" section with "LiteLLM admin", opening the gateway host's LiteLLM UI in a new tab; that UI SHALL go straight to Keycloak sign-in (SSO auto-redirect). Members MUST NOT see admin or group-admin entries.

#### Scenario: Admin sees the LiteLLM admin link
- **WHEN** a user with the `keyconnect-admin` role signs in
- **THEN** the sidebar shows the member entries plus an "Admin" section with "LiteLLM admin" linking to `https://gateway.<domain>/ui/` in a new tab
- **AND** opening it signs the admin in through Keycloak without LiteLLM's username and password form

#### Scenario: Group admin sees My group
- **WHEN** a user with the `keyconnect-group-admin` role and home group "platform" signs in
- **THEN** the sidebar shows the member entries plus "My group · platform" with Members, Spare order, Sharing and Audit, and the role "Group admin"

#### Scenario: Member sees no admin entries
- **WHEN** a user without the `keyconnect-admin` or `keyconnect-group-admin` role signs in
- **THEN** the sidebar has no "Admin" or "My group" section and no link to an admin host

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the Keycloak browser session ends and the browser shows Keycloak's login page

#### Scenario: Sign out keeps the desktop app signed in
- **WHEN** the user clicks Sign out in the web client while the desktop app on "work-laptop" is signed in
- **THEN** the desktop app stays signed in, because its offline session is independent of the browser session

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch and a "Download
for <OS>" button with system requirements. Every installer of the current version and the server files SHALL sit below it in
two closed sections, "All downloads" and "Server", with file name, size and Download, and no commands. Installer downloads on this page MUST
use short-lived signed URLs from this server under `/downloads/<version>/`.

#### Scenario: Windows visitor
- **WHEN** a user on Windows opens the Desktop app page
- **THEN** Windows is preselected, "Download for Windows" downloads the x64 Setup.exe and a link offers the ARM64 Setup.exe
- **AND** "All downloads" and "Server" are closed

#### Scenario: Linux visitor
- **WHEN** a user on Linux opens the Desktop app page and selects "See all Linux downloads"
- **THEN** "Download for Linux" downloads the x86_64 AppImage and "All downloads" opens with the .deb and arm64 files

#### Scenario: Mac visitor
- **WHEN** a user on macOS opens the Desktop app page (browsers report "Intel" on Apple silicon too)
- **THEN** "Download for macOS" downloads the Apple silicon (arm64) .dmg and a link offers the Intel (x64) .dmg

#### Scenario: Every installer listed
- **WHEN** the user opens "All downloads"
- **THEN** the table lists the macOS .dmg for arm64 and x64, the Windows Setup.exe and portable .zip for x64 and ARM64, and the AppImage and .deb for both x86_64 and arm64 (10 files)

#### Scenario: System not recognized
- **WHEN** no system can be preselected (a phone or ChromeOS)
- **THEN** "All downloads" is open from the start

#### Scenario: Signed download link
- **WHEN** a signed-in user clicks Download for the 0.9.0 macOS .dmg
- **THEN** the link points under `/downloads/0.9.0/` and carries `sig` and `exp` query parameters

## ADDED Requirements

### Requirement: One visual system
The sign-in page, web client, LiteLLM plugin and desktop app SHALL use the same design tokens, brand mark and icon set, as
`ui-contract.md` and the written style in the `keyconnect-design` skill describe them. The key mark SHALL head every sidebar and window.
Amber SHALL fill only the mark, the main action, the current page, focus, counts that wait for the user and small
underlined text links.

#### Scenario: From sign-in to the plugin
- **WHEN** a realm admin signs in and opens KeyConnect in the LiteLLM admin site
- **THEN** the key mark, colours, type and buttons are the same as on the sign-in page

#### Scenario: A token changes
- **WHEN** a colour is changed in one surface's `tokens.css` only
- **THEN** the release tests fail

### Requirement: Pages use few words
A page SHALL introduce itself with at most one sentence of 80 characters, and SHALL NOT show text that explains how to click
or repeats a label. Longer help SHALL be in the user docs.

#### Scenario: Accounts page
- **WHEN** a realm admin opens Accounts
- **THEN** the introduction is "Every connected account, by provider."

### Requirement: Invitations on the home page
A user with a pending group invite SHALL see an invitation card at the top of every web client page, naming the inviting group admin and group, with "Join" and "No thanks", until they answer or it expires.

#### Scenario: Invitation card
- **WHEN** Kenji invited Ana to "design" and Ana opens the web client
- **THEN** a card reads "Kenji invites you to join design as an ask-only member. You can ask design members for tokens; your keys and accounts stay in platform." with "Join" and "No thanks"

#### Scenario: Invitation card on a phone
- **WHEN** Ana opens the web client on a 375 px wide screen with a pending invite
- **THEN** the card text keeps the card's width and "No thanks" and "Join" sit side by side below it, each at least 44 px tall

### Requirement: Group admin pages stay quiet and read plainly
Group admin pages and the join page SHALL NOT announce an edit the page already shows, SHALL update a dialog in place when it changes step, and SHALL use plain words with no ids, status codes or sort keys.

#### Scenario: Default limit changed
- **WHEN** Ana picks another default limit
- **THEN** the select shows it and no notification appears

#### Scenario: Add person validation
- **WHEN** Ana presses Continue with an empty email
- **THEN** the error appears inside the open dialog and the dialog does not animate again

#### Scenario: Phone row action and dialog
- **WHEN** Ana uses a row action or a dialog on a 375 px wide screen
- **THEN** the action sits under the row text at least 44 px tall, the dialog's buttons stay in view while its body scrolls, and an email address in the dialog never breaks mid-word

#### Scenario: Preview with no account
- **WHEN** no account can answer in the preview
- **THEN** it says the person would be told there is no room, without a status code

## MODIFIED Requirements

### Requirement: Second step on the login page
Only for an admin whose second check is due (web-security "Admins confirm a second check once per period"), the theme
SHALL show "Two-step verification" with a 6-digit "Verification code" field, "Verify and sign in", "Use a different
account" and "Use a passkey". An invalid code MUST show "Enter the 6-digit code." with focus on the field. Members
SHALL never see this page.

#### Scenario: Short code
- **WHEN** an admin enters 12345 and submits
- **THEN** the page shows "Enter the 6-digit code." and focus returns to the code field

#### Scenario: Member never sees the step
- **WHEN** a member signs in with a password
- **THEN** the web client opens with no "Two-step verification" page

## REMOVED Requirements

### Requirement: Linux signature verification on the download page
**Reason**: user decision: checksums, keys and verify commands are not something the people on this page need; the desktop
app checks its own updates.
**Migration**: the server still serves `SHA256SUMS`, the public key and the `.asc` files under `/updates/<version>/`; the
commands are in `docs/members/desktop-app.md` and `docs/deploy.md`.
