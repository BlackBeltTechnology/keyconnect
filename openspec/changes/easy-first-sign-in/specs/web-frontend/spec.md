# Spec Delta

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

## MODIFIED Requirements

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements, and an "All downloads" table listing every installer of the current version (set in release-deployment) with file name, size and Download. The button SHALL offer the installer for the visitor's processor when the browser tells it; otherwise Apple silicon on macOS and x64 on Windows and Linux; and any file for that system when the server has no other. Installer downloads on this page MUST use short-lived signed URLs from this server under `/downloads/<version>/`.

#### Scenario: Windows visitor
- **WHEN** a user on Windows x64 opens the Desktop app page
- **THEN** Windows is preselected, "Download for Windows" downloads the x64 Setup.exe and a link offers the ARM64 Setup.exe

#### Scenario: Linux visitor
- **WHEN** a user on x86_64 Linux opens the Desktop app page
- **THEN** "Download for Linux" downloads the x86_64 AppImage and the page lists the .deb and arm64 files

#### Scenario: Mac visitor
- **WHEN** a user on macOS opens the Desktop app page (browsers report "Intel" on Apple silicon too)
- **THEN** "Download for macOS" downloads the Apple silicon (arm64) .dmg and a link offers the Intel (x64) .dmg

#### Scenario: ARM computer
- **WHEN** a user on Windows ARM64 or arm64 Linux opens the page and the browser tells the processor
- **THEN** the button downloads the ARM64 Setup.exe or the arm64 AppImage

#### Scenario: Every installer listed
- **WHEN** the user views "All downloads"
- **THEN** the table lists the macOS .dmg for arm64 and x64, the Windows Setup.exe and portable .zip for x64 and ARM64, and the AppImage and .deb for both x86_64 and arm64 (10 files)

#### Scenario: Signed download link
- **WHEN** a signed-in user clicks Download for the 0.9.0 macOS .dmg
- **THEN** the link points under `/downloads/0.9.0/` and carries `sig` and `exp` query parameters
