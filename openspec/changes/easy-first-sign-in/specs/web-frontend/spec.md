# Spec Delta

## ADDED Requirements

### Requirement: Installer names carry the server address
The website SHALL offer every desktop installer under its release name followed by `@<host>[,<port>]` before the extension, taken from
the server's configured public address. The file's bytes, its signature and `SHA256SUMS` SHALL stay those of the release.

#### Scenario: Download from a server on its own port
- **WHEN** a user of https://kc.example.com:8443 downloads the Linux package
- **THEN** the browser saves `keyconnect_0.5.0_amd64@kc.example.com,8443.deb` with the release's checksum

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
