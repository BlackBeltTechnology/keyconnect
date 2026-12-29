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
