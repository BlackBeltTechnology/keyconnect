# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Open in app carries only the server address`
- TO: `### Requirement: Open in app carries no credential and names nobody`

## ADDED Requirements

### Requirement: Installer names carry the server address
The website SHALL offer every desktop installer under its release name followed by `@<host>[_<port>]` before the extension, taken from
the server's configured public address. The file's bytes, its signature and `SHA256SUMS` SHALL stay those of the release.

#### Scenario: Download from a server on its own port
- **WHEN** a user of https://kc.example.com:8443 downloads the Linux package
- **THEN** the browser saves `keyconnect_0.5.0_amd64@kc.example.com_8443.deb` with the release's checksum

#### Scenario: Test stack over plain http
- **WHEN** the server's public address is `http://localhost:8480`
- **THEN** the installers keep their release names, because the app accepts https servers only

### Requirement: Desktop app page shows the path
The Desktop app page SHALL show three numbered steps for the selected system: Download (the button and its alternatives), Install (one line for that system) and Open and sign in (with "Open in app" for an app that is already installed or asks for an address). Without a selected system it shows no steps.

#### Scenario: macOS visitor
- **WHEN** a user on macOS opens the page
- **THEN** it shows "1. Download", "2. Install" and "3. Open and sign in", and one amber button, "Download for macOS"

### Requirement: A new person lands on the Desktop app page
Someone who signs up through an invite link SHALL land on the Desktop app page with one line: their group and the next step. On a
device without an installer the line SHALL tell them to open the page on their computer. Someone who already has an account SHALL land
on Usage as before.

#### Scenario: Signed up through a link
- **WHEN** Lea signs up through an invite link to "design" on her laptop
- **THEN** the Desktop app page shows "You're in design. Next: get the desktop app."

#### Scenario: Signed up on a phone
- **WHEN** Lea does the same on her phone
- **THEN** the line reads "You're in design. Next: open this page on your computer to get the desktop app."

#### Scenario: Existing person
- **WHEN** a person with an account and a group joins through a link
- **THEN** Usage opens

### Requirement: The phone menu behaves like a dialog
On a phone the open menu of the web client and of the plugin SHALL keep Tab inside it. Escape and a tap beside it SHALL close it, and the
focus SHALL return to the menu button. While it is closed, Tab SHALL NOT reach its links.

#### Scenario: Keyboard at 390 px
- **WHEN** a person opens the menu, presses Tab past its last link and then Escape
- **THEN** the focus went round inside the menu, the menu is closed and the menu button has the focus

## MODIFIED Requirements

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements. Every installer of the current version (set in release-deployment) and the server files SHALL sit below it in two closed sections, "All downloads" and "Server", with file name, size and Download, and no commands. The button SHALL offer the installer for the visitor's processor when the browser tells it; otherwise Apple silicon on macOS and x64 on Windows and Linux; and any file for that system when the server has no other. On Linux the other format SHALL be a second button, the `.deb` comes first when the browser names Debian or Ubuntu, and the Install step SHALL say in one line how to start the AppImage. Installer downloads on this page MUST use short-lived signed URLs from this server under `/downloads/<version>/`.

#### Scenario: Windows visitor
- **WHEN** a user on Windows x64 opens the Desktop app page
- **THEN** Windows is preselected, "Download for Windows" downloads the x64 Setup.exe and a link offers the ARM64 Setup.exe
- **AND** "All downloads" and "Server" are closed

#### Scenario: Linux visitor
- **WHEN** a user on x86_64 Linux opens the Desktop app page and selects "See all Linux downloads"
- **THEN** "Download for Linux" downloads the x86_64 AppImage, a second button downloads the .deb, and "All downloads" opens with the arm64 files too

#### Scenario: Mac visitor
- **WHEN** a user on macOS opens the Desktop app page (browsers report "Intel" on Apple silicon too)
- **THEN** "Download for macOS" downloads the Apple silicon (arm64) .dmg and a link offers the Intel (x64) .dmg

#### Scenario: ARM computer
- **WHEN** a user on Windows ARM64 or arm64 Linux opens the page and the browser tells the processor
- **THEN** the button downloads the ARM64 Setup.exe or the arm64 AppImage

#### Scenario: Every installer listed
- **WHEN** the user opens "All downloads"
- **THEN** the table lists the macOS .dmg for arm64 and x64, the Windows Setup.exe and portable .zip for x64 and ARM64, and the AppImage and .deb for both x86_64 and arm64 (10 files)

#### Scenario: System not recognized
- **WHEN** no system can be preselected (a phone or ChromeOS)
- **THEN** "All downloads" is open from the start

#### Scenario: Signed download link
- **WHEN** a signed-in user clicks Download for the 0.9.0 macOS .dmg
- **THEN** the link points under `/downloads/0.9.0/` and carries `sig` and `exp` query parameters

### Requirement: Open in app carries no credential and names nobody
"Open in app" on the Desktop app page SHALL open `keyconnect://open?server=https://<server>&who=<code>`: the server address and the short code of web-security, no sign-in code, token, name, email or user id. Devices without a desktop app (phones, tablets, ChromeOS) SHALL NOT show it. The desktop app then signs in on its own (desktop-client).

#### Scenario: Open in app link
- **WHEN** the user on `keyconnect.example.com` clicks "Open in app"
- **THEN** the browser opens `keyconnect://open?server=https://keyconnect.example.com&who=<12 hex digits>`

#### Scenario: Phone
- **WHEN** the user opens the page on a phone
- **THEN** there is no "Open in app"

### Requirement: API access page
The API access page SHALL show the endpoint `https://<server>/v1` with a copy button and recommend `openai-responses` for every model, with Claude Code using the Anthropic setting. It SHALL explain that `/v1/models` is served by KeyConnect with provider-prefixed ids such as `anthropic/claude-sonnet-4-5`, that a bare id works when exactly one provider has it, and that the list follows the group's accounts and new releases within the hour. While the person's model list is empty, the page SHALL say "No models yet" and what to do.

#### Scenario: Copy base URL
- **WHEN** the user clicks "Copy base URL"
- **THEN** `https://<server>/v1` is copied and that button alone shows "Copied" for about 1.5 seconds (see "Copy feedback in place")

#### Scenario: Model id format explained
- **WHEN** the user reads the model list section
- **THEN** it names `GET /v1/models` and shows the example id `anthropic/claude-sonnet-4-5`

#### Scenario: Snippets use prefixed ids
- **WHEN** the user views any snippet that names a model
- **THEN** the model id is provider-prefixed, for example `anthropic/claude-sonnet-4-5`

#### Scenario: No usable account
- **WHEN** no account in the group gives the person a model
- **THEN** the page shows "No models yet. Connect an account in the desktop app, or ask your group to share one."
