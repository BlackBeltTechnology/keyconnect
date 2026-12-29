# Spec Delta

## ADDED Requirements

### Requirement: Installer names carry the server address
The website SHALL offer every desktop installer under its release name followed by `@<host>[,<port>]` before the extension, taken from
the server's configured public address. The file's bytes, its signature and `SHA256SUMS` SHALL stay those of the release.

#### Scenario: Download from a server on its own port
- **WHEN** a user of https://kc.example.com:8443 downloads the Linux package
- **THEN** the browser saves `keyconnect_0.5.0_amd64@kc.example.com,8443.deb` with the release's checksum
