# Spec Delta

## MODIFIED Requirements

### Requirement: Generic installer, server from the user
The app SHALL contain no compiled server address, domain or group. It MUST get the server address from the name of the installer the
website offered, from the website's "Open in app" link or from the address the user types once, and get group, accounts, models and
rules from the server API. An address from an installer's name SHALL only be a suggestion: https only, used only while the app knows no
server, shown to the user before the browser opens, and never opening the browser by itself.

#### Scenario: Installer from the website
- **WHEN** Ana installs `KeyConnect-0.5.0-arm64@kc.example.com.dmg` and starts the app for the first time
- **THEN** the app shows kc.example.com with "Sign in", and after the browser sign-in it is connected without an address being typed

#### Scenario: Installer from GitHub
- **WHEN** the installer's name carries no address
- **THEN** the app asks for the server address

#### Scenario: Hostile name
- **WHEN** a file in Downloads is named `KeyConnect-9.9.9-x64@http,evil.exe` or names an address with a path or credentials
- **THEN** the app ignores it and asks for the server address

#### Scenario: Typed server address
- **WHEN** the user types `keyconnect.example.com` on the Server step
- **THEN** the app uses `https://keyconnect.example.com` for every server call
