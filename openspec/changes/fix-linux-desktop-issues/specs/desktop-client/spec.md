## MODIFIED Requirements

### Requirement: Token storage
The app SHALL keep one refresh token per remembered account in the OS keychain and in no file. A token MUST only ever be sent to the server and issuer of its own account: The app's screens call the API with the active account's token only; a notification action ("Only the active account is live") uses its own account's token on that account's server; a revoke uses only the revoked account's own issuer. On Linux without a secret service, the app MUST keep tokens in memory only, ask the user to sign in at each start and show a notice that sign-in cannot be remembered on this computer; remembered accounts stay listed, each showing "Sign in". Keychain access MUST NOT be able to crash or stall a sign-in: on Linux it SHALL run outside the app's async workers, and a keychain write that fails SHALL end the sign-in signed in with the token kept in memory only and the same notice.

#### Scenario: Linux without secret service
- **WHEN** the AppImage starts on a Linux desktop with no secret service
- **THEN** the app shows the notice, asks the user to sign in and writes no token to disk

#### Scenario: Two accounts in the keychain
- **WHEN** the app holds accounts "Ben Miller" on `https://kc.localhost:8443` (active) and "Ben Miller" on `https://keyconnect.example.com`
- **THEN** the keychain holds one entry per account, the screens' API calls carry only the kc.localhost token, and the keyconnect.example.com token is sent to no kc.localhost address

#### Scenario: Linux accounts without secret service
- **WHEN** the AppImage starts with two remembered accounts and no secret service
- **THEN** both accounts are listed showing "Sign in" and no token is read from or written to disk

#### Scenario: Sign-in on Ubuntu GNOME with gnome-keyring
- **WHEN** a user of the `.deb` on Ubuntu 24.04 GNOME signs in through Firefox
- **THEN** the app finishes signing in, the refresh token is stored in gnome-keyring, and `pending_revokes` holds no entry for this sign-in

#### Scenario: Keychain write fails
- **WHEN** the keychain refuses to store the token after a successful browser sign-in
- **THEN** the app leaves "Finish in your browser", is signed in, and shows "Sign-in cannot be remembered on this computer. You will sign in at each start."

#### Scenario: Keychain does not answer
- **WHEN** the Linux keyring does not answer a write after a successful browser sign-in (an unlock prompt left open, a stalled secret service)
- **THEN** within a minute the app leaves "Finish in your browser", is signed in with the token in memory only, and shows the same notice

### Requirement: Popover look per platform
The popover SHALL look native per platform. macOS: a native NSPopover (arrow at the menu-bar icon, system material, shadow, animation). Windows 11: a flyout at the tray icon, off the taskbar on any edge, rounded, Mica (Acrylic fallback), opaque on Windows 10, short slide. Ubuntu GNOME: a rounded panel with shadow under the tray icon (centred on the pointer where the tray was clicked, on that pointer's monitor, just below the top bar and inside the work area; top right under the top bar when the pointer position is unknown), closed by Escape and focus loss. The tray icon is the KeyConnect key. All themes MUST keep WCAG 2.2 AA.

#### Scenario: Arrow under the menu-bar icon
- **WHEN** the user clicks the KeyConnect key icon in the macOS menu bar
- **THEN** a native popover opens under the icon with its arrow pointing at it

#### Scenario: Key icon follows the menu bar
- **WHEN** the macOS menu bar is dark
- **THEN** the key icon is drawn light, as a template image tinted by the system

#### Scenario: Taskbar at the top
- **WHEN** the Windows taskbar is at the top of the screen and the user clicks the tray icon
- **THEN** the flyout opens at the tray icon just below the taskbar, inside the work area

#### Scenario: GNOME panel from the tray menu
- **WHEN** the user chooses Open KeyConnect in the tray menu on Ubuntu GNOME with the KeyConnect icon in the middle of the top bar's right side
- **THEN** the panel opens under the icon, just below the top bar, not at the opposite side of the screen
- **AND** pressing Escape or clicking another window closes it

#### Scenario: Icon near the screen edge
- **WHEN** the KeyConnect icon is the rightmost tray icon and the panel is wider than the space to its right
- **THEN** the panel is moved left so it stays fully inside the work area

#### Scenario: Two monitors
- **WHEN** the top bar with the tray is on the left of two monitors and the user opens the panel from it
- **THEN** the panel opens on the left monitor under the icon, not on the other monitor

#### Scenario: Wayland without XWayland
- **WHEN** the GNOME session runs Wayland without XWayland
- **THEN** the panel opens centred on the screen

## ADDED Requirements

### Requirement: keyconnect links on Linux
The Linux desktop entry SHALL pass the opened link to the app (`Exec=keyconnect-desktop %u` with `MimeType=x-scheme-handler/keyconnect`), so a `keyconnect://` link reaches the app as on macOS and Windows.

#### Scenario: Open in app link on Ubuntu
- **WHEN** a user on Ubuntu clicks "Open in app" (`keyconnect://open?server=https://kc.example.com`) in the browser
- **THEN** KeyConnect starts or comes to the front and asks "Connect to kc.example.com?"
