# Spec Delta

## MODIFIED Requirements

### Requirement: Tray menu
Right-clicking the tray icon SHALL show a menu with: People asking you (with count), Ask for tokens…, Connect an account…, Open metrics, API access, Settings… and Quit KeyConnect. Open metrics and API access MUST open those pages of the web client in the browser. While the setup wizard or the sign-in screen shows, People asking you, Ask for tokens…, Connect an account… and Settings… MUST be disabled and MUST NOT leave it. Open metrics and API access MUST be enabled only when a server is stored.

#### Scenario: API access from the tray
- **WHEN** the user chooses API access in the tray menu
- **THEN** the web client's API access page opens in the default browser

#### Scenario: Open metrics from the tray
- **WHEN** the user chooses Open metrics in the tray menu
- **THEN** the web client's `/metrics` page opens in the default browser

#### Scenario: First run before a server is stored
- **WHEN** the setup wizard is on the Server step with no server stored and the user right-clicks the tray icon
- **THEN** People asking you, Ask for tokens…, Connect an account…, Open metrics, API access and Settings… are disabled, and Quit KeyConnect is enabled

#### Scenario: First run after the server is stored
- **WHEN** the setup wizard has stored keyconnect.example.com on the Server step but is not finished, and the user right-clicks the tray icon
- **THEN** Open metrics and API access are enabled, and People asking you, Ask for tokens…, Connect an account… and Settings… are disabled

#### Scenario: Signed out after setup
- **WHEN** the app shows "Sign in to KeyConnect" for the stored server keyconnect.example.com
- **THEN** the tray menu has Open metrics and API access enabled, and People asking you, Ask for tokens…, Connect an account… and Settings… disabled

#### Scenario: Setup done
- **WHEN** the wizard was finished and the user is signed in
- **THEN** every tray menu item is enabled

#### Scenario: A screen request during setup keeps the wizard
- **WHEN** the app shows the setup wizard and a request to open Settings, Asks, Ask for tokens or Connect an account reaches the app window (for example from a tray menu built before the state was known)
- **THEN** the window stays on the setup wizard and no Back button leads to Accounts

#### Scenario: Open KeyConnect during setup on Linux
- **WHEN** on Linux the user chooses Open KeyConnect in the tray menu before the wizard is finished
- **THEN** the popover opens on the setup wizard
