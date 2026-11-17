# web-frontend Specification

## Purpose
Define the web client that users reach after Keycloak sign-in (API access, Desktop app download, six metrics tabs) and the KeyConnect theme for Keycloak's login page, copied 1:1 from the approved web mockup.

## ADDED Requirements

### Requirement: Everything is behind sign-in
The web client SHALL have no sign-in form and no public page. Every page MUST require a signed-in session; a visitor without one MUST be sent to Keycloak's login page. After sign-in, `/` MUST open the metrics Overview. An unknown address MUST show "Page not found" with a "Go to overview" link.

#### Scenario: Visitor without a session
- **WHEN** a visitor without a session opens `/metrics/cost`
- **THEN** the browser is redirected to Keycloak's login page and no web client content is shown

#### Scenario: Landing after sign-in
- **WHEN** a signed-in user opens `/`
- **THEN** the metrics Overview page is shown

#### Scenario: Unknown page
- **WHEN** a signed-in user opens an address that does not exist
- **THEN** the page shows "Page not found", "This address does not exist." and a "Go to overview" link

### Requirement: Sidebar navigation without admin
The sidebar SHALL show the KeyConnect brand, API access, Desktop app, a "Metrics" section with Overview, Cost and tokens, Performance, Reliability, Accounts and People, and the user's name with role (Administrator or Member) and a Sign out button. The web client MUST NOT contain admin pages or any link to the LiteLLM admin site, for members and admins alike.

#### Scenario: Admin sees the same navigation
- **WHEN** a user with the Keycloak admin role signs in
- **THEN** the sidebar has the same entries as for a member and no admin page or admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the Keycloak session ends and the browser shows Keycloak's login page

### Requirement: API access page
The API access page SHALL show the endpoint `https://<server>/v1` with a copy button and the advice to register it as OpenAI Responses for every model, with Claude Code using the Anthropic setting. It SHALL explain that the model list at `/v1/models` follows the group's accounts and new releases within the hour.

#### Scenario: Copy base URL
- **WHEN** the user clicks "Copy base URL"
- **THEN** `https://<server>/v1` is copied and a "Copied to clipboard" toast appears

### Requirement: Personal API keys
The API access page SHALL list the user's own API keys with name, key prefix, models, last used, status (Active or Revoked) and a Revoke action for active keys. "New key" MUST show the full key once with "Copy it now, it won't be shown again."; afterwards only the prefix is shown. Revoking a key MUST stop it working immediately.

#### Scenario: Create a key
- **WHEN** the user clicks "New key"
- **THEN** a "Key created" message shows the full key once with "Copy it now, it won't be shown again."
- **AND** later views show only the key prefix

#### Scenario: Revoke a key
- **WHEN** the user clicks Revoke on the key "laptop"
- **THEN** the message "laptop stops working now." appears and the key's status becomes Revoked

### Requirement: Copy-only tool snippets
"Set up a tool" SHALL offer pi, Claude Code, Codex and OpenAI SDK, each with where the setting lives and a snippet that uses the base URL and the KEYCONNECT_API_KEY environment variable, plus a Copy button. KeyConnect MUST NOT read, write or update any file on the user's computer; the page says "KeyConnect never edits files on your computer."

#### Scenario: pi snippet
- **WHEN** the user selects pi
- **THEN** the snippet shows a `keyconnect` provider with the base URL, `"api": "openai-responses"` and `$KEYCONNECT_API_KEY`, located in `~/.pi/agent/models.json`

#### Scenario: Claude Code snippet
- **WHEN** the user selects Claude Code
- **THEN** the snippet sets ANTHROPIC_BASE_URL to the server address without `/v1` and ANTHROPIC_AUTH_TOKEN to `$KEYCONNECT_API_KEY`

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements, and an "All downloads" table listing every installer: macOS universal .dmg, Windows x64 and ARM64 .msi, Linux AppImage, .deb and .rpm, with file name, size and Download. Downloads MUST use short-lived signed URLs from this server.

#### Scenario: Windows visitor
- **WHEN** a user on Windows opens the Desktop app page
- **THEN** Windows is preselected and "Download for Windows" downloads the x64 .msi

#### Scenario: Every installer listed
- **WHEN** the user views "All downloads"
- **THEN** the table lists the .dmg, both .msi files, the AppImage, the .deb and the .rpm for the current version

### Requirement: Open in app and server address
The Desktop app page SHALL offer "Open in app", which signs the installed app in as the current user with a one-time code that expires in 60 seconds, and a "Connect to this server" panel showing the server address with copy, the signed-in user and group, and "Updates: Automatic, from this server".

#### Scenario: Open in app
- **WHEN** the user clicks "Open in app"
- **THEN** the desktop app is opened with a one-time code and the page says the code expires in 60 seconds

### Requirement: Shared metrics header
Every metrics tab SHALL start with the same header: title and description, time range (1h, 24h, 7d, 30d), Refresh and "Open full metrics". Below it a scope control offers "Me" and "My group (<group>)"; admins also get "All groups" with a Group filter. A note says "You can see only <group>." for members or "Admins can see every group." for admins. The metrics tool vendor MUST NOT be named.

#### Scenario: Member scope options
- **WHEN** a member of "platform" opens any metrics tab
- **THEN** the scope offers only "Me" and "My group (platform)" and the note reads "You can see only platform."

#### Scenario: Admin group filter
- **WHEN** an admin selects "All groups"
- **THEN** a Group filter appears with "All groups" and each group's name

#### Scenario: Open full metrics
- **WHEN** the user clicks "Open full metrics"
- **THEN** the full metrics tool opens with the same sign-in and scope rules described in usage-kpis

### Requirement: Metrics tabs content
The six tabs SHALL render the KPIs from usage-kpis for the chosen scope and range: Overview (Requests, Tokens, Cost at list price, Time to first token p50, Requests and cost chart, Top models, Top people outside "Me"), Cost and tokens, Performance, Reliability, Accounts (per-account usage bars per window with owner, Gifts and Group labels, Value this month, Status) and People.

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
Keycloak's login page SHALL use the KeyConnect theme under `/auth`: a brand panel with "One team. Every AI subscription.", a short description, an app screenshot matching the theme and animated quota bars, beside a "Sign in" form (Email, Password with show toggle, Forgot password?, Keep me signed in, Continue with GitHub, Continue with single sign-on) and a theme button. On small screens the panels stack.

#### Scenario: Wrong password
- **WHEN** the user submits a wrong password
- **THEN** an inline alert reads "That email and password don't match. Check them and try again." and focus moves to the password field

#### Scenario: Missing field
- **WHEN** the user submits without an email
- **THEN** an alert reads "Enter your email and password." and focus moves to the email field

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
