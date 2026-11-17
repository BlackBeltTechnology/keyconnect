# web-frontend Specification

## Purpose
Define the web client that users reach after Keycloak sign-in (API access, Desktop app download, six metrics tabs) and the KeyConnect theme for Keycloak's login page, copied 1:1 from the approved web mockup.

## ADDED Requirements

### Requirement: Everything is behind sign-in
The web client SHALL have no sign-in form and no public page. Every page MUST require a signed-in browser session (session cookie and CSRF rules in web-security); a visitor without one MUST be sent to Keycloak's login page. After sign-in, `/` MUST open the metrics Overview. An unknown address MUST show "Page not found" with a "Go to overview" link.

#### Scenario: Visitor without a session
- **WHEN** a visitor without a session opens `/metrics/cost`
- **THEN** the browser is redirected to Keycloak's login page and no web client content is shown

#### Scenario: Landing after sign-in
- **WHEN** a signed-in user opens `/`
- **THEN** the browser is sent to `/metrics` and the metrics Overview page is shown

#### Scenario: Unknown page
- **WHEN** a signed-in user opens `/metrics/nothing-here`
- **THEN** the page shows "Page not found", "This address does not exist." and a "Go to overview" link

### Requirement: Real page paths with history routing
Each web client page SHALL have its own real path served by keyconnect-api using history routing, not hash fragments: `/metrics`, `/metrics/cost`, `/metrics/performance`, `/metrics/reliability`, `/metrics/accounts`, `/metrics/people`, `/api-access` and `/download`. Opening or reloading any of these paths directly MUST return the web client showing that page.

#### Scenario: Reload a metrics tab
- **WHEN** a signed-in user on `/metrics/reliability` reloads the browser
- **THEN** keyconnect-api returns the web client and the Reliability tab is shown at the same path

#### Scenario: Navigation changes the path
- **WHEN** the user clicks "Cost and tokens" in the sidebar
- **THEN** the address bar shows `/metrics/cost` without a `#` and the browser Back button returns to the previous page

### Requirement: Sidebar navigation without admin
The sidebar SHALL show the KeyConnect brand, API access, Desktop app, a "Metrics" section with Overview, Cost and tokens, Performance, Reliability, Accounts and People, and the user's name with role (Administrator or Member) and a Sign out button. The web client MUST NOT contain admin pages or any link to the LiteLLM admin site, for members and admins alike.

#### Scenario: Admin sees the same navigation
- **WHEN** a user with the `keyconnect-admin` role signs in
- **THEN** the sidebar has the same entries as for a member and no admin page or admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the Keycloak session ends and the browser shows Keycloak's login page

### Requirement: Signed-in devices
The account menu SHALL list the user's signed-in desktop app devices (Keycloak sessions of the desktop client) with device name and last use, each with a Revoke action. Revoking MUST end that Keycloak session so the app must sign in again. Token rotation rules are defined by web-security.

#### Scenario: Revoke a laptop
- **WHEN** the user clicks Revoke next to the device "work-laptop"
- **THEN** the device leaves the list and the app on "work-laptop" shows the sign-in step on its next server call

### Requirement: Open asks are answered in the desktop app
Sharing actions (ask, answer, give, stop a gift, reorder the queue) SHALL be available only in the desktop app, and the web client SHALL say so plainly. When the user has open asks waiting for an answer, the web client MUST show their count with the text "Answer in the desktop app".

#### Scenario: Two open asks
- **WHEN** two people are waiting for the signed-in user's answer
- **THEN** the web client shows the count 2 with "Answer in the desktop app" and offers no Yes or No buttons

### Requirement: API access page
The API access page SHALL show the endpoint `https://<server>/v1` with a copy button and recommend registering it as OpenAI Responses (`openai-responses`) for every model, with Claude Code using the Anthropic setting. It SHALL explain that the model list at `/v1/models` is served by KeyConnect, shows provider-prefixed ids such as `anthropic/claude-sonnet-4-5` and follows the group's accounts and new releases within the hour.

#### Scenario: Copy base URL
- **WHEN** the user clicks "Copy base URL"
- **THEN** `https://<server>/v1` is copied and a "Copied to clipboard" toast appears

#### Scenario: Model id format explained
- **WHEN** the user reads the model list section
- **THEN** it names `GET /v1/models` and shows the example id `anthropic/claude-sonnet-4-5`

### Requirement: Personal API keys
The API access page SHALL list the user's own API keys with name, key prefix, models, last used, status (Active or Revoked) and a Revoke action for active keys. "New key" MUST show the full key once, starting with `sk-kc-` (or LiteLLM's default `sk-` when the pinned version refuses custom key values, see identity), with "Copy it now, it won't be shown again."; afterwards only the prefix is shown.

#### Scenario: Create a key
- **WHEN** the user clicks "New key"
- **THEN** a "Key created" message shows the full key starting with `sk-kc-` once with "Copy it now, it won't be shown again."
- **AND** later views show only the key prefix

### Requirement: Revoking a key
Revoking a key SHALL delete it in LiteLLM and invalidate LiteLLM's key cache so the key stops working on every LiteLLM replica within 60 seconds. The page MUST say the key stops working within a minute.

#### Scenario: Revoke a key
- **WHEN** the user clicks Revoke on the key "laptop"
- **THEN** the message "laptop stops working within a minute." appears and the key's status becomes Revoked

#### Scenario: Revoked key refused on every replica
- **WHEN** 60 seconds have passed since "laptop" was revoked and requests with it reach each of 2 LiteLLM replicas
- **THEN** every request is refused with HTTP 401

### Requirement: Copy-only tool snippets
"Set up a tool" SHALL offer pi, Claude Code, Codex and OpenAI SDK, each with where the setting lives and a snippet that uses the base URL and the KEYCONNECT_API_KEY environment variable, plus a Copy button. KeyConnect MUST NOT read, write or update any file on the user's computer; the page says "KeyConnect never edits files on your computer."

#### Scenario: pi snippet
- **WHEN** the user selects pi
- **THEN** the snippet shows a `keyconnect` provider with the base URL, `"api": "openai-responses"` and `$KEYCONNECT_API_KEY`, located in `~/.pi/agent/models.json`

#### Scenario: Claude Code snippet
- **WHEN** the user selects Claude Code
- **THEN** the snippet sets ANTHROPIC_BASE_URL to the server address without `/v1` and ANTHROPIC_AUTH_TOKEN to `$KEYCONNECT_API_KEY`

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements, and an "All downloads" table listing every installer of the current version (set in release-deployment) with file name, size and Download. Downloads MUST use short-lived signed URLs from this server.

#### Scenario: Windows visitor
- **WHEN** a user on Windows x64 opens the Desktop app page
- **THEN** Windows is preselected and "Download for Windows" downloads the x64 .msi

#### Scenario: Every installer listed
- **WHEN** the user views "All downloads"
- **THEN** the table lists the macOS .dmg, the x64 and ARM64 .msi files, and the AppImage, .deb and .rpm for both x86_64 and arm64

### Requirement: Linux signature verification on the download page
The Desktop app page SHALL show the GPG public key fingerprint used to sign the Linux installers, a link to the public key and the `SHA256SUMS` file, and a one-line verification command for each Linux format.

#### Scenario: Verify a .deb
- **WHEN** a Linux user opens "All downloads"
- **THEN** the page shows the GPG key fingerprint and a command that checks the .deb against its detached signature

### Requirement: Open in app carries only the server address
"Open in app" on the Desktop app page SHALL open the link `keyconnect://open?server=https://<server>` and carry nothing else: no code, token or user identity. The desktop app then signs in on its own (desktop-client).

#### Scenario: Open in app link
- **WHEN** the user on `keyconnect.example.com` clicks "Open in app"
- **THEN** the browser opens `keyconnect://open?server=https://keyconnect.example.com` and the link contains no code or token

### Requirement: Connect to this server panel
The Desktop app page SHALL show a "Connect to this server" panel with the server address and a copy button, the signed-in user and group, and update information: "Updates: Automatic, from this server" for macOS, Windows and AppImage, and "Download new versions from this page" for .deb and .rpm.

#### Scenario: Linux package update note
- **WHEN** the Linux switch is selected
- **THEN** the panel says AppImage updates automatically and .deb and .rpm are updated from this page

### Requirement: Shared metrics header
Every metrics tab SHALL start with the same header: title and description, time range (1h, 24h, 7d, 30d) and Refresh. Below it a scope control offers "Me" and "My group (<group>)"; admins also get "All groups" with a Group filter. A note says "You can see only <group>." for members or "Admins can see every group." for admins. The header MUST NOT offer any button that leaves the web client for another metrics tool.

#### Scenario: Member scope options
- **WHEN** a member of "platform" opens any metrics tab
- **THEN** the scope offers only "Me" and "My group (platform)" and the note reads "You can see only platform."

#### Scenario: Admin group filter
- **WHEN** an admin selects "All groups"
- **THEN** a Group filter appears with "All groups" and each group's name

#### Scenario: No external metrics button
- **WHEN** any user opens any metrics tab
- **THEN** the header shows range, Refresh and scope and no "Open full metrics" button

### Requirement: Metrics tabs content
The six tabs SHALL render the KPIs from the KPI API (usage-kpis) for the chosen scope and range: Overview (Requests, Tokens, Cost at list price, Time to first token p50, Requests and cost chart, Top models, Top people outside "Me"), Cost and tokens, Performance, Reliability, Accounts (per-account usage bars per window with owner, Gifts and Group labels, Value this month, Status) and People. The tabs are the only metrics interface for members and admins.

#### Scenario: Accounts tab split bar
- **WHEN** the user opens the Accounts tab
- **THEN** each subscription window shows a bar with direct labels for the owner, Gifts and Group and the percent used

#### Scenario: People with scope Me
- **WHEN** the user opens People with scope "Me"
- **THEN** the page shows "Switch to your group" with a "Show my group" button that switches the scope to My group

### Requirement: Loading, empty and error states
Each metrics tab SHALL show skeleton panels while loading, an error state with a retry action when loading fails, and, when no requests exist in range, "No requests in this time range" with a "Show last 30 days" button.

#### Scenario: Empty range
- **WHEN** the selected range has no requests
- **THEN** the tab shows "No requests in this time range" and "Show last 30 days" sets the range to 30d

### Requirement: Themes follow the system
The web client and the Keycloak login theme SHALL default to the system theme: light or dark from the OS, and high contrast when the OS asks for more contrast, following live OS changes. One theme button SHALL cycle System, Light, Dark, High contrast; its label names the current and next theme. The choice MUST be remembered on the device.

#### Scenario: OS asks for more contrast
- **WHEN** the preference is System and the OS setting "more contrast" is on
- **THEN** the high contrast theme is applied

#### Scenario: OS switches to light
- **WHEN** the preference is System and the OS changes from dark to light while the page is open
- **THEN** the page switches to the light theme without reload

#### Scenario: User picks a theme
- **WHEN** the theme is System and the user clicks the theme button
- **THEN** the theme becomes Light and stays Light after reload on that device

### Requirement: Keycloak login theme
Keycloak's login page SHALL use the KeyConnect theme under `/auth`: a brand panel with "One team. Every AI subscription.", a short description, an app screenshot matching the theme and animated quota bars, beside a "Sign in" form (Email, Password with show toggle, Forgot password?, Keep me signed in, one button per configured identity provider) and a theme button. On small screens the panels stack.

#### Scenario: Wrong password
- **WHEN** the user submits a wrong password
- **THEN** an inline alert reads "That email and password don't match. Check them and try again." and focus moves to the password field

#### Scenario: Missing field
- **WHEN** the user submits without an email
- **THEN** an alert reads "Enter your email and password." and focus moves to the email field

### Requirement: Identity provider buttons follow configuration
The login theme SHALL show a "Continue with <name>" button only for each identity provider configured in the Keycloak realm, and none when no identity provider is configured.

#### Scenario: Only GitHub configured
- **WHEN** the realm has exactly one identity provider, GitHub
- **THEN** the login page shows "Continue with GitHub" and no other identity provider button

#### Scenario: No identity provider
- **WHEN** the realm has no identity provider
- **THEN** the login page shows only the email and password form

### Requirement: Keep me signed in is Keycloak remember-me
"Keep me signed in" SHALL map to Keycloak remember-me, which only lengthens the Keycloak SSO session. It MUST NOT change KeyConnect's own session timeouts (idle 8 hours, absolute 30 days, see web-security).

#### Scenario: Remember-me checked
- **WHEN** the user signs in with "Keep me signed in" checked and then makes no web client request for 8 hours
- **THEN** the KeyConnect session has expired and the next page load signs in again through Keycloak without asking for the password

### Requirement: Second step on the login page
When Keycloak requires a second factor, the theme SHALL show "Two-step verification" with a 6-digit "Verification code" field, "Verify and sign in", "Use a different account" and "Use a security key". An invalid code MUST show "Enter the 6-digit code." with focus on the field.

#### Scenario: Short code
- **WHEN** the user enters 12345 and submits
- **THEN** the page shows "Enter the 6-digit code." and focus returns to the code field

### Requirement: Accessibility and copy rules
Every web client and login theme screen SHALL pass WCAG 2.2 AA in the light, dark and high contrast themes, put a label above every field, give status an icon and text (never colour alone), stop background motion under reduced motion, and use no em dashes in visible text.

#### Scenario: Reduced motion
- **WHEN** the OS requests reduced motion
- **THEN** the animated quota bars on the login page do not move

#### Scenario: Automated audit
- **WHEN** an axe audit runs on each page in each of the three themes
- **THEN** it reports no WCAG 2.2 AA violations
