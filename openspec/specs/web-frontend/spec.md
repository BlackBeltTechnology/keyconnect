# web-frontend Specification

## Purpose
Define the web client that users reach after Keycloak sign-in (API access, Desktop app download, six metrics tabs) and the KeyConnect theme for Keycloak's login page, copied 1:1 from the approved web mockup.

## Requirements

### Requirement: Everything is behind sign-in
The web client SHALL have no sign-in form and no public page with data. Every page MUST require a signed-in browser session (web-security); a visitor without one MUST be sent to Keycloak's login page through the sign-in routes `/api/web/auth/*`. Static web client assets (scripts, styles, fonts, images) are public and carry no data. After sign-in, `/` MUST open the metrics Overview. An unknown address MUST show "Page not found" with a "Go to overview" link.

#### Scenario: Visitor without a session
- **WHEN** a visitor without a session opens `/metrics/cost`
- **THEN** the browser is redirected to Keycloak's login page and no web client content is shown

#### Scenario: Static asset without a session
- **WHEN** a visitor without a session requests `/js/app.js`
- **THEN** the response is HTTP 200 with the script and it contains no user, group or usage data

#### Scenario: Landing after sign-in
- **WHEN** a signed-in user opens `/`
- **THEN** the browser is sent to `/metrics` and the metrics Overview page is shown

#### Scenario: Unknown page
- **WHEN** a signed-in user opens `/metrics/nothing-here`
- **THEN** the page shows "Page not found", "This address does not exist." and a "Go to overview" link

### Requirement: Real page paths with history routing
Each web client page SHALL have its own real path served by keyconnect-api using history routing, not hash fragments: `/metrics`, `/metrics/cost`, `/metrics/performance`, `/metrics/reliability`, `/metrics/accounts`, `/metrics/people`, `/api-access` (the mockup's `#/api`) and `/download`. Opening or reloading any of these paths directly MUST return the web client showing that page. Pages MUST load their assets from root-absolute URLs and call the server only under `/api/web/*`.

#### Scenario: Assets on a nested path
- **WHEN** a signed-in user opens `/metrics/cost` directly
- **THEN** every stylesheet and script is requested from a root-absolute path such as `/js/app.js` and none returns 404

#### Scenario: Reload a metrics tab
- **WHEN** a signed-in user on `/metrics/reliability` reloads the browser
- **THEN** keyconnect-api returns the web client and the Reliability tab is shown at the same path

#### Scenario: Navigation changes the path
- **WHEN** the user clicks "Cost and tokens" in the sidebar
- **THEN** the address bar shows `/metrics/cost` without a `#` and the browser Back button returns to the previous page

### Requirement: Old API page path redirects
The web path `/api` SHALL redirect with HTTP 301 to `/api-access`.

#### Scenario: Old API page path
- **WHEN** a signed-in user opens `/api`
- **THEN** the response is HTTP 301 to `/api-access`

### Requirement: Sidebar navigation with an admin link
The sidebar SHALL show the KeyConnect brand, API access, Desktop app, a "Metrics" section with Overview, Cost and tokens, Performance, Reliability, Accounts and People, and the user's name with role (Administrator or Member) and a Sign out button. Admins SHALL also get an "Admin" section with "LiteLLM admin", opening the gateway host's LiteLLM UI in a new tab; that UI SHALL go straight to Keycloak sign-in (SSO auto-redirect). Members MUST NOT see admin entries.

#### Scenario: Admin sees the LiteLLM admin link
- **WHEN** a user with the `keyconnect-admin` role signs in
- **THEN** the sidebar shows the member entries plus an "Admin" section with "LiteLLM admin" linking to `https://gateway.<domain>/ui/` in a new tab
- **AND** opening it signs the admin in through Keycloak without LiteLLM's username and password form

#### Scenario: Member sees no admin entries
- **WHEN** a user without the `keyconnect-admin` role signs in
- **THEN** the sidebar has no "Admin" section and no link to an admin host

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the Keycloak browser session ends and the browser shows Keycloak's login page

#### Scenario: Sign out keeps the desktop app signed in
- **WHEN** the user clicks Sign out in the web client while the desktop app on "work-laptop" is signed in
- **THEN** the desktop app stays signed in, because its offline session is independent of the browser session

### Requirement: Signed-in devices
The account menu SHALL list the user's signed-in desktop app devices (offline sessions of the desktop client) with only the device label the app sent at sign-in and last use, each with a Revoke action. The mockup's location and IP per device are illustrative and not shown. Revoking MUST delete that offline session. The app then stops working within 5 minutes (the access token lifetime, web-security) and must sign in again.

#### Scenario: Revoke a laptop
- **WHEN** the user clicks Revoke next to the device "work-laptop"
- **THEN** the device leaves the list and within 5 minutes the app on "work-laptop" shows the sign-in step

#### Scenario: Device row content
- **WHEN** the user opens the devices list with one device "work-laptop" last used 2 hours ago
- **THEN** the row shows "work-laptop", the last use and Revoke, and no location or IP address

### Requirement: Open asks are answered in the desktop app
Sharing actions (ask, answer, give, stop a gift, reorder the queue) SHALL be available only in the desktop app, and the web client SHALL say so plainly. When the user has open asks waiting for an answer, the web client MUST show their count with the text "Answer in the desktop app", read from keyconnect-api under `/api/web/*` on each page load.

#### Scenario: Two open asks
- **WHEN** two people are waiting for the signed-in user's answer
- **THEN** the web client shows the count 2 with "Answer in the desktop app" and offers no Yes or No buttons

### Requirement: API access page
The API access page SHALL show the endpoint `https://<server>/v1` with a copy button and recommend `openai-responses` for every model, with Claude Code using the Anthropic setting. It SHALL explain that `/v1/models` is served by KeyConnect with provider-prefixed ids such as `anthropic/claude-sonnet-4-5`, that a bare id works when exactly one provider has it, and that the list follows the group's accounts and new releases within the hour.

#### Scenario: Copy base URL
- **WHEN** the user clicks "Copy base URL"
- **THEN** `https://<server>/v1` is copied and that button alone shows "Copied" for about 1.5 seconds (see "Copy feedback in place")

#### Scenario: Model id format explained
- **WHEN** the user reads the model list section
- **THEN** it names `GET /v1/models` and shows the example id `anthropic/claude-sonnet-4-5`

#### Scenario: Snippets use prefixed ids
- **WHEN** the user views any snippet that names a model
- **THEN** the model id is provider-prefixed, for example `anthropic/claude-sonnet-4-5`

### Requirement: Families listed for chat completions
The API access page SHALL list each family that fails the `openai-responses` conformance run as "use chat completions for <family>" until it passes (see `protocol-conformance`), and MUST NOT recommend `openai-responses` for it.

#### Scenario: Family listed for chat completions
- **WHEN** the Kimi family is listed after failing the `openai-responses` conformance run
- **THEN** the page shows "use chat completions for Kimi"

### Requirement: Personal API keys
The API access page SHALL list the user's own API keys with name, key prefix, models, last used, status (Active or Suspended) and a Revoke action; revoked keys are deleted and MUST NOT be listed. "New key" MUST show the full key once, starting with `sk-kc-` (or LiteLLM's default `sk-` when the pinned version refuses custom key values, see identity), with "Copy it now, it won't be shown again."; afterwards only the prefix is shown.

#### Scenario: Create a key
- **WHEN** the user clicks "New key"
- **THEN** a "Key created" message shows the full key starting with `sk-kc-` once with "Copy it now, it won't be shown again."
- **AND** later views show only the key prefix

### Requirement: One key per submit and unique key names
One activation of the "New key" form (Enter, a click, a double click, Enter followed by a click) MUST create exactly one key: "Create key" is disabled and reads "Creating…" while the request is in flight. Key names SHALL be unique per user among listed keys, compared case-insensitively; a name in use MUST be refused with HTTP 409 (`keyconnect_conflict`) and the inline message "You already have a key with this name.", and nothing is issued.

#### Scenario: Double submit creates one key
- **WHEN** the user presses Enter in the Name field and then clicks "Create key" before the first answer arrives
- **THEN** exactly one `POST /api/web/keys` is sent, "Create key" is disabled while it is pending, and one key is created

#### Scenario: Name already in use
- **WHEN** the user creates a key named "boti2" while a listed key "Boti2" exists
- **THEN** the server answers 409 `keyconnect_conflict` without issuing a key and the dialog shows "You already have a key with this name." with "Create key" enabled again

### Requirement: Revoking a key
Revoking a key deletes it. Revoke SHALL first ask "Revoke key <name>? Tools using it stop working immediately." with Cancel and "Revoke key". Confirming SHALL block the key in LiteLLM at once and invalidate LiteLLM's key cache so it stops working on every LiteLLM replica within 60 seconds; the LiteLLM key is then deleted in the background. The page MUST remove the key from the list only after the server confirmed the block; a failure keeps it listed as Active.

#### Scenario: Revoke a key
- **WHEN** the user clicks Revoke on the key "laptop" and confirms "Revoke key laptop? Tools using it stop working immediately."
- **THEN** the message "laptop no longer works and is deleted." appears and "laptop" is no longer listed
- **AND** the LiteLLM key is deleted, not only blocked

#### Scenario: Revoke cancelled
- **WHEN** the user clicks Revoke on "laptop" and then Cancel
- **THEN** no request is sent and "laptop" stays listed as Active

#### Scenario: Revoked key refused on every replica
- **WHEN** 60 seconds have passed since "laptop" was revoked and requests with it reach each of 2 LiteLLM replicas
- **THEN** every request is refused with HTTP 401

### Requirement: Copy-only tool snippets
"Set up a tool" SHALL offer pi, Claude Code, Codex and OpenAI SDK, each with where the setting lives and a snippet that uses the base URL and the KEYCONNECT_API_KEY environment variable, plus a Copy button. For pi it SHALL first show the KeyConnect pi package, then the manual `models.json` block as the alternative. KeyConnect MUST NOT read, write or update any file on the user's computer; the page says "KeyConnect never edits files on your computer."

#### Scenario: pi snippet
- **WHEN** the user selects pi
- **THEN** the snippet shows `pi install npm:@blackbelt-technology/pi-keyconnect` and `/login keyconnect` with the server address to enter, and the `KEYCONNECT_BASE_URL` / `KEYCONNECT_API_KEY` alternative
- **AND** the alternative block shows a `keyconnect-manual` provider with the base URL, `"api": "openai-responses"` and `$KEYCONNECT_API_KEY`, located in `~/.pi/agent/models.json`
- **AND** the page advises using only one of them, and lists "use chat completions for <family>" for each listed family

#### Scenario: Old pi block
- **WHEN** the user selects pi
- **THEN** the snippet says "Using the KeyConnect pi package? Remove an older `keyconnect` entry from models.json (it clashes with the package's `keyconnect` provider) and start a new conversation after switching."

#### Scenario: Claude Code snippet
- **WHEN** the user selects Claude Code
- **THEN** the snippet sets ANTHROPIC_BASE_URL to the server address without `/v1` and ANTHROPIC_AUTH_TOKEN to `$KEYCONNECT_API_KEY`

### Requirement: Copy feedback in place
Every copy button (copyable values on the API access and Desktop app pages, the new key in its dialog, the tool snippets) SHALL show its feedback in place: only that button switches its icon (and label, where it has one) to "Copied" for about 1.5 seconds. Copying MUST NOT re-render the page or dialog, shift the layout or move the focus; no toast is shown. A refused clipboard shows "Could not copy" and no "Copied".

#### Scenario: Copy without re-render
- **WHEN** the user clicks the "Set up a tool" Copy button
- **THEN** the snippet is copied, that button alone reads "Copied" for about 1.5 seconds at the same size and position, the page's DOM nodes are kept and the focus stays on the button

### Requirement: Desktop app download page
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements, and an "All downloads" table listing every installer of the current version (set in release-deployment) with file name, size and Download. Installer downloads on this page MUST use short-lived signed URLs from this server under `/downloads/<version>/`.

#### Scenario: Windows visitor
- **WHEN** a user on Windows opens the Desktop app page
- **THEN** Windows is preselected, "Download for Windows" downloads the x64 Setup.exe and a link offers the ARM64 Setup.exe

#### Scenario: Linux visitor
- **WHEN** a user on Linux opens the Desktop app page
- **THEN** "Download for Linux" downloads the x86_64 AppImage and the page lists the .deb and arm64 files

#### Scenario: Mac visitor
- **WHEN** a user on macOS opens the Desktop app page (browsers report "Intel" on Apple silicon too)
- **THEN** "Download for macOS" downloads the Apple silicon (arm64) .dmg and a link offers the Intel (x64) .dmg

#### Scenario: Every installer listed
- **WHEN** the user views "All downloads"
- **THEN** the table lists the macOS .dmg for arm64 and x64, the Windows Setup.exe and portable .zip for x64 and ARM64, and the AppImage and .deb for both x86_64 and arm64 (10 files)

#### Scenario: Signed download link
- **WHEN** a signed-in user clicks Download for the 0.9.0 macOS .dmg
- **THEN** the link points under `/downloads/0.9.0/` and carries `sig` and `exp` query parameters

### Requirement: Download page on an unsupported OS
When the visitor's operating system is not macOS, Windows or Linux, the Desktop app page SHALL preselect no OS and show a "not available for this device" note above the full "All downloads" table.

#### Scenario: Phone visitor
- **WHEN** a user on Android opens the Desktop app page
- **THEN** no OS is preselected, the note "not available for this device" is shown and the table lists every installer

### Requirement: Linux signature verification on the download page
The Desktop app page SHALL show the GPG public key fingerprint used to sign the Linux installers, a link to the public key and the `SHA256SUMS` file, and a one-line verification command for each Linux file that has a detached signature: `gpg --verify` against its `.asc` (.deb and AppImage). The mockup's single checksum command is replaced by these (exception to the mockup).

#### Scenario: Verify a .deb
- **WHEN** a Linux user opens "All downloads"
- **THEN** the page shows the GPG key fingerprint and a command that checks the .deb against its detached signature

#### Scenario: Verify an AppImage
- **WHEN** a Linux user views the verification commands
- **THEN** the AppImage line is `gpg --verify KeyConnect-0.9.0-x64.AppImage.asc KeyConnect-0.9.0-x64.AppImage`

### Requirement: Open in app carries only the server address
"Open in app" on the Desktop app page SHALL open the link `keyconnect://open?server=https://<server>` and carry nothing else: no code, token or user identity. The desktop app then signs in on its own (desktop-client).

#### Scenario: Open in app link
- **WHEN** the user on `keyconnect.example.com` clicks "Open in app"
- **THEN** the browser opens `keyconnect://open?server=https://keyconnect.example.com` and the link contains no code or token

### Requirement: Connect to this server panel
The Desktop app page SHALL show a "Connect to this server" panel with the server address and a copy button, the signed-in user and group, and update information: "Updates: Automatic, from this server" for macOS, Windows and AppImage, and "Download new versions from this page" for .deb.

#### Scenario: Linux package update note
- **WHEN** the Linux switch is selected
- **THEN** the panel says AppImage updates automatically and .deb is updated from this page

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

### Requirement: One chart style on the metrics tabs
Every time-series chart on the metrics tabs SHALL use one shared style (uPlot defaults themed by tokens: same axes, gridlines, font, legend below and tooltip), one unit per axis and locale time ticks.

#### Scenario: Latency axis in seconds
- **WHEN** the Performance tab shows latencies of a few seconds
- **THEN** every tick on that axis is in seconds ("0 s", "1.00 s"), never "0 ms", and time ticks read like "15:00" or "Nov 20"

#### Scenario: Sparse and empty series
- **WHEN** a series has a single value in the range
- **THEN** it is drawn as a visible point
- **AND** a chart without any value says "Not enough data yet"

### Requirement: Metrics tabs content
The six tabs SHALL render the KPIs from the KPI API (usage-kpis) for the chosen scope and range: Overview (Requests, Tokens, Cost at list price, Time to first token p50, Requests and cost chart, Top models, Top people outside "Me"), Cost and tokens, Performance, Reliability, Accounts (per-account usage bars per window, Value this month, Status) and People. The KPI data comes from KeyConnect's `request_events` only. The tabs are the only metrics interface for members and admins.

#### Scenario: People with scope Me
- **WHEN** the user opens People with scope "Me"
- **THEN** the page shows "Switch to your group" with a "Show my group" button that switches the scope to My group

#### Scenario: People lists members without requests
- **WHEN** the user opens People with scope "My group" and the group has a member with no requests in the range and a member who never signed in
- **THEN** each member has a row; a member without requests shows "No requests in this range" in muted text instead of zeros, and a member who never signed in shows a "Not signed in yet" chip
- **AND** the empty state appears only when the group has no members

#### Scenario: Failover hidden without retry
- **WHEN** the deployment runs without the retry option and the user opens Reliability
- **THEN** the tab shows no failover count

### Requirement: Model insight in the Performance tab
The Performance tab SHALL show model insight (usage-kpis) next to each model: intelligence index, median speed, median time to first token, prices with attribution, and remaining quota. Remaining quota for a model MUST be the caller's room on the accounts that serve that model in their group.

#### Scenario: Model row with insight
- **WHEN** a member opens Performance and `anthropic/claude-sonnet-4-5` has mapped insight data and is served by 2 accounts where the member has 30% and 15% room
- **THEN** the model row shows the insight values with attribution and the member's remaining room on those 2 accounts

### Requirement: Metrics tabs load within the KPI budget
Each metrics tab SHALL get its KPI data within the KPI API budget (usage-kpis): p95 under 500 ms for scope My group and range 30d with 1 million `request_events` rows.

#### Scenario: Group scope over 30 days
- **WHEN** 1 million `request_events` rows exist and members open Overview with scope My group and range 30d repeatedly
- **THEN** the KPI calls have a p95 under 500 ms

### Requirement: Admin without a group in metrics
For an admin in no group, the scopes "Me" and "My group" SHALL show "You have no group" with no data, and "All groups" MUST work. For an admin in two or more groups, "Me" and "My group" SHALL show "Your account needs exactly one group" (HTTP 403) and "All groups" MUST work.

#### Scenario: Admin without a group
- **WHEN** an admin who is in no group selects "Me"
- **THEN** the tab shows "You have no group" and selecting "All groups" shows every group's KPIs

#### Scenario: Admin in two groups
- **WHEN** an admin in "platform" and "data" selects "My group"
- **THEN** the tab shows "Your account needs exactly one group" and selecting "All groups" shows every group's KPIs

### Requirement: Accounts tab split and value
The Accounts tab usage bar SHALL split each window into owner, Gifts, Group and Outside KeyConnect with direct labels. Each row SHALL be titled with the account name, with the provider and the owner under it. Value this month SHALL be shown with "for $X fee" when the monthly fee is known (the detected plan's price or the owner's plan fee); when the fee is unknown it SHALL show "Value this month" alone.

#### Scenario: Accounts tab split bar
- **WHEN** the user opens the Accounts tab
- **THEN** each subscription window shows a bar with direct labels for the owner, Gifts, Group and Outside KeyConnect and the percent used

#### Scenario: Use outside KeyConnect
- **WHEN** a window's provider total is 40% and KeyConnect attributed 32% to the owner, gifts and group
- **THEN** the Outside KeyConnect segment shows 8%

#### Scenario: No fee known
- **WHEN** the account's plan is unknown and the owner set no plan fee
- **THEN** the account shows Value this month with no "value vs fee" line

#### Scenario: Fee from the detected plan
- **WHEN** Ana's account named "Work" is a Claude Max plan
- **THEN** its row reads "Work" with "Claude · Ana Lima" under it and its value shows "for $100.00 fee"

### Requirement: Loading, empty and error states
Each metrics tab SHALL show skeleton panels while loading, an error state with a retry action when loading fails, and, when no requests exist in range, "No requests in this time range" with a "Show last 30 days" button.

#### Scenario: Empty range
- **WHEN** the selected range has no requests
- **THEN** the tab shows "No requests in this time range" and "Show last 30 days" sets the range to 30d

### Requirement: Pages refresh on their own
Every metrics tab and the API access page SHALL refresh their data every 60 seconds while the browser tab is visible. A hidden tab MUST NOT refresh; shown again with data 60 seconds old or older, it SHALL refresh at once. No refresh SHALL run while a dialog is open or a field has focus; it runs once that ends. The Desktop app page does not refresh on its own.

#### Scenario: Open tab stays current
- **WHEN** a member keeps Overview open and visible for 2 minutes while requests come in
- **THEN** the page refreshes twice without any action

#### Scenario: Hidden tab
- **WHEN** the tab is hidden for 10 minutes and then shown again
- **THEN** no request is sent while it is hidden and the page refreshes once as soon as it is shown

#### Scenario: Dialog open
- **WHEN** the New key dialog is open on API access for 3 minutes
- **THEN** the page does not refresh until the dialog closes

### Requirement: Quiet refresh
A refresh, automatic or by Refresh once the page has data, MUST be quiet: no skeleton, no flicker, no scroll jump and no focus loss; elements stay in place, charts get the new values in place and table rows are updated in place. Next to Refresh (on API access: next to New key) the page SHALL show "Updated <hh:mm>".

#### Scenario: Values change in place
- **WHEN** Overview refreshes while the user has scrolled down and Refresh has focus
- **THEN** the numbers and charts change in place, the scroll position and focus stay, and the header shows "Updated" with the time of that refresh

### Requirement: Failed refresh backs off
A failed refresh MUST keep the shown data, add one inline "Couldn't refresh." before the "Updated" time and show no toast, then retry after 2, 4, 8 minutes, at most every 10 minutes. A successful refresh removes the note and returns to every 60 seconds.

#### Scenario: Server unreachable
- **WHEN** the KPI API answers 500 for 10 minutes
- **THEN** the page keeps the last data with one "Couldn't refresh." note, shows no toast and tries again after 2, 4 and 8 minutes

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
Keycloak's login page SHALL use the KeyConnect theme under `/auth`: a brand panel with "One team. Every AI subscription.", a short description, an app screenshot matching the theme and animated quota bars, beside a "Sign in" form (Email with passkey autofill, Password with show toggle, Forgot password?, Keep me signed in, "Use a passkey", one button per configured identity provider) and a theme button, with the KeyConnect favicon. On small screens the panels stack.

#### Scenario: Wrong password
- **WHEN** the user submits a wrong password
- **THEN** an inline alert reads "That email and password don't match. Check them and try again." and focus moves to the password field

#### Scenario: Missing field
- **WHEN** the user submits without an email
- **THEN** an alert reads "Enter your email and password." and focus moves to the email field

### Requirement: Every Keycloak page uses the KeyConnect layout
Every page the realm can show under `/auth` SHALL render with the KeyConnect login layout and components, as the sign-in page does: sign-in, reset password, two-step code, security key, required actions (update password, set up OTP or a security key, add a passkey, update profile, verify email), select authenticator, error, info, page expired and logout confirm. No page SHALL show Keycloak's default look, icon fonts or unstyled markup.

#### Scenario: Update password after a temporary password
- **WHEN** an admin set a temporary password and the user signs in with it
- **THEN** the "Update password" page shows the KeyConnect card, inputs and buttons in light and dark themes
- **AND** no element uses an icon font or Keycloak's default PatternFly classes

### Requirement: Identity provider buttons follow configuration
The login theme SHALL show a "Continue with <name>" button only for each identity provider configured in the Keycloak realm, and none when no identity provider is configured.

#### Scenario: Only GitHub configured
- **WHEN** the realm has exactly one identity provider, GitHub
- **THEN** the login page shows "Continue with GitHub" and no other identity provider button

#### Scenario: No identity provider
- **WHEN** the realm has no identity provider
- **THEN** the login page shows only the email and password form

### Requirement: Keep me signed in is Keycloak remember-me
"Keep me signed in" SHALL map to Keycloak remember-me, which only lengthens the Keycloak SSO session. It MUST NOT change KeyConnect's own session timeouts (idle 8 hours, absolute 30 days, see web-security). The realm sets remember-me idle and max to 30 days (web-security).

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

### Requirement: Screens not drawn in the mockup
Content the specs define but the web mockup does not draw or draws differently SHALL follow the spec text and reuse the mockup's components and tokens (D13 exceptions): system requirements, Outside KeyConnect segment, provider-prefixed model ids, chat completions family list, Linux per-format verify commands, devices list details, "You have no group", model insight and the Updates line. Mockup data rows no spec defines are illustrative only.

#### Scenario: System requirements
- **WHEN** the Desktop app page shows the system requirements under "Download for macOS"
- **THEN** they use an existing mockup component and theme tokens and no new component is introduced

#### Scenario: Snippet model id differs from the mockup
- **WHEN** the pi snippet names a Claude model while the mockup shows the bare id `claude-sonnet-5-5`
- **THEN** the live snippet uses the provider-prefixed id, for example `anthropic/claude-sonnet-4-5`
