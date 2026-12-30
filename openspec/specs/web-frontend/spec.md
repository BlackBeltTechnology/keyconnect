# web-frontend Specification

## Purpose
Define the web client that users reach after Keycloak sign-in (API access, Desktop app download, six metrics tabs) and the KeyConnect theme for Keycloak's login page, copied 1:1 from the approved web mockup.

## Requirements

### Requirement: Everything is behind sign-in
The web client SHALL have no sign-in form and no public page with data. Every page MUST require a signed-in browser session (web-security); a visitor without one MUST be sent to Keycloak's login page through the sign-in routes `/api/web/auth/*`. Static web client assets (scripts, styles, fonts, images) are public and carry no data. After sign-in, `/` MUST open the Usage page. An unknown address MUST show "Page not found" with a "Go to Usage" link.

#### Scenario: Visitor without a session
- **WHEN** a visitor without a session opens `/metrics/performance`
- **THEN** the browser is redirected to Keycloak's login page and no web client content is shown

#### Scenario: Static asset without a session
- **WHEN** a visitor without a session requests `/js/app.js`
- **THEN** the response is HTTP 200 with the script and it contains no user, group or usage data

#### Scenario: Landing after sign-in
- **WHEN** a signed-in user opens `/`
- **THEN** the browser is sent to `/metrics` and the Usage page is shown

#### Scenario: Unknown page
- **WHEN** a signed-in user opens `/metrics/nothing-here`
- **THEN** the page shows "Page not found", "This address does not exist." and a "Go to Usage" link

### Requirement: Real page paths with history routing
Each web client page SHALL have its own real path served by keyconnect-api using history routing, not hash fragments: `/metrics` (Usage), `/metrics/performance`, `/metrics/accounts`, `/metrics/people`, `/api-access` (the mockup's `#/api`) and `/download`. Opening or reloading any of these paths directly MUST return the web client showing that page. Pages MUST load their assets from root-absolute URLs and call the server only under `/api/web/*`.

#### Scenario: Assets on a nested path
- **WHEN** a signed-in user opens `/metrics/performance` directly
- **THEN** every stylesheet and script is requested from a root-absolute path such as `/js/app.js` and none returns 404

#### Scenario: Reload a metrics tab
- **WHEN** a signed-in user on `/metrics/people` reloads the browser
- **THEN** keyconnect-api returns the web client and the People page is shown at the same path

#### Scenario: Navigation changes the path
- **WHEN** the user clicks "Performance" in the sidebar
- **THEN** the address bar shows `/metrics/performance` without a `#` and the browser Back button returns to the previous page

### Requirement: Old API page path redirects
The web path `/api` SHALL redirect with HTTP 301 to `/api-access`.

#### Scenario: Old API page path
- **WHEN** a signed-in user opens `/api`
- **THEN** the response is HTTP 301 to `/api-access`

### Requirement: Sidebar navigation with an admin link
The sidebar SHALL show the KeyConnect brand, API access, Desktop app, a "Metrics" section with Usage, Performance, Accounts and People, and the user's name with role (Administrator, Group admin or Member) and a Sign out button. Group admins SHALL also get a "My group" section with Members, Accounts and Sharing rules. Admins SHALL also get an "Admin" section with "LiteLLM admin", opening the gateway host's LiteLLM UI in a new tab; that UI SHALL go straight to Keycloak sign-in (SSO auto-redirect). Members MUST NOT see admin or group-admin entries.

#### Scenario: Admin sees the LiteLLM admin link
- **WHEN** a user with the `keyconnect-admin` role signs in
- **THEN** the sidebar shows the member entries plus an "Admin" section with "LiteLLM admin" linking to `https://gateway.<domain>/ui/` in a new tab
- **AND** opening it signs the admin in through Keycloak without LiteLLM's username and password form

#### Scenario: Group admin sees My group
- **WHEN** a user with the `keyconnect-group-admin` role and home group "platform" signs in
- **THEN** the sidebar shows the member entries plus "My group · platform" with Members, Accounts and Sharing rules, and the role "Group admin"

#### Scenario: Member sees no admin entries
- **WHEN** a user without the `keyconnect-admin` or `keyconnect-group-admin` role signs in
- **THEN** the sidebar has no "Admin" or "My group" section and no link to an admin host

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
The API access page SHALL show the endpoint `https://<server>/v1` with a copy button and recommend `openai-responses` for every model, with Claude Code using the Anthropic setting. It SHALL explain that `/v1/models` is served by KeyConnect with provider-prefixed ids such as `anthropic/claude-sonnet-4-5`, that a bare id works when exactly one provider has it, and that the list follows the group's accounts and new releases within the hour. While the person's model list is empty, the page SHALL say "No models yet" and what to do.

#### Scenario: Copy base URL
- **WHEN** the user clicks "Copy base URL"
- **THEN** `https://<server>/v1` is copied and that button alone shows "Copied" for about 1.5 seconds (see "Copy feedback in place")

#### Scenario: Model id format explained
- **WHEN** the user reads the model list section
- **THEN** it names `GET /v1/models` and shows the example id `anthropic/claude-sonnet-4-5`

#### Scenario: Snippets use prefixed ids
- **WHEN** the user views any snippet that names a model
- **THEN** the model id is provider-prefixed, for example `anthropic/claude-sonnet-4-5`

#### Scenario: No usable account
- **WHEN** no account in the group gives the person a model
- **THEN** the page shows "No models yet. Connect an account in the desktop app, or ask your group to share one."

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
The Desktop app page SHALL preselect the visitor's operating system, offer a macOS, Windows and Linux switch, a "Download for <OS>" button with system requirements. Every installer of the current version (set in release-deployment) and the server files SHALL sit below it in two closed sections, "All downloads" and "Server", with file name, size and Download, and no commands. The button SHALL offer the installer for the visitor's processor when the browser tells it; otherwise Apple silicon on macOS and x64 on Windows and Linux; and any file for that system when the server has no other. On Linux the other format SHALL be a second button, the `.deb` comes first when the browser names Debian or Ubuntu, and the Install step SHALL say in one line how to start the AppImage. Installer downloads on this page MUST use short-lived signed URLs from this server under `/downloads/<version>/`.

#### Scenario: Windows visitor
- **WHEN** a user on Windows x64 opens the Desktop app page
- **THEN** Windows is preselected, "Download for Windows" downloads the x64 Setup.exe and a link offers the ARM64 Setup.exe
- **AND** "All downloads" and "Server" are closed

#### Scenario: Linux visitor
- **WHEN** a user on x86_64 Linux opens the Desktop app page and selects "See all Linux downloads"
- **THEN** "Download for Linux" downloads the x86_64 AppImage, a second button downloads the .deb, and "All downloads" opens with the arm64 files too

#### Scenario: Mac visitor
- **WHEN** a user on macOS opens the Desktop app page (browsers report "Intel" on Apple silicon too)
- **THEN** "Download for macOS" downloads the Apple silicon (arm64) .dmg and a link offers the Intel (x64) .dmg

#### Scenario: ARM computer
- **WHEN** a user on Windows ARM64 or arm64 Linux opens the page and the browser tells the processor
- **THEN** the button downloads the ARM64 Setup.exe or the arm64 AppImage

#### Scenario: Every installer listed
- **WHEN** the user opens "All downloads"
- **THEN** the table lists the macOS .dmg for arm64 and x64, the Windows Setup.exe and portable .zip for x64 and ARM64, and the AppImage and .deb for both x86_64 and arm64 (10 files)

#### Scenario: System not recognized
- **WHEN** no system can be preselected (a phone or ChromeOS)
- **THEN** "All downloads" is open from the start

#### Scenario: Signed download link
- **WHEN** a signed-in user clicks Download for the 0.9.0 macOS .dmg
- **THEN** the link points under `/downloads/0.9.0/` and carries `sig` and `exp` query parameters

### Requirement: Download page on an unsupported OS
When the visitor's operating system is not macOS, Windows or Linux, the Desktop app page SHALL preselect no OS and show a "not available for this device" note above the full "All downloads" table.

#### Scenario: Phone visitor
- **WHEN** a user on Android opens the Desktop app page
- **THEN** no OS is preselected, the note "not available for this device" is shown and the table lists every installer

### Requirement: Open in app carries no credential and names nobody
"Open in app" on the Desktop app page SHALL open `keyconnect://open?server=https://<server>&who=<code>`: the server address and the short code of web-security, no sign-in code, token, name, email or user id. Devices without a desktop app (phones, tablets, ChromeOS) SHALL NOT show it. The desktop app then signs in on its own (desktop-client).

#### Scenario: Open in app link
- **WHEN** the user on `keyconnect.example.com` clicks "Open in app"
- **THEN** the browser opens `keyconnect://open?server=https://keyconnect.example.com&who=<12 hex digits>`

#### Scenario: Phone
- **WHEN** the user opens the page on a phone
- **THEN** there is no "Open in app"

### Requirement: Connect to this server panel
The Desktop app page SHALL show a "Connect to this server" panel with the server address and a copy button, the signed-in user and group, and update information: "Updates: Automatic, from this server" for macOS, Windows and AppImage, and "Download new versions from this page" for .deb.

#### Scenario: Linux package update note
- **WHEN** the Linux switch is selected
- **THEN** the panel says AppImage updates automatically and .deb is updated from this page

### Requirement: Shared metrics header
Every metrics tab SHALL start with the same header: title and description, time range (1h, 24h, 7d, 30d) and Refresh. Below it a scope control offers "Me" and "My group (<group>)"; admins also get "All groups" with a Group filter. People SHALL NOT offer "Me", because it compares people; when one scope is left, the scope row SHALL be hidden. Scope, group and time range SHALL be part of the address of every metrics page, like the models and people. A note says "You can see only <group>." for members or "Admins can see every group." for admins. The header MUST NOT offer any button that leaves the web client for another metrics tool.

#### Scenario: Member scope options
- **WHEN** a member of "platform" opens any metrics tab except People
- **THEN** the scope offers only "Me" and "My group (platform)" and the note reads "You can see only platform."

#### Scenario: Shared link
- **WHEN** an admin opens Performance with "All groups", "design" and 7d and sends the address to another admin
- **THEN** it opens with the same scope, group and range, also after a reload and on the next metrics page

#### Scenario: Shared link opened by a member
- **WHEN** a member of "platform" opens that address with a People filter of someone in "design"
- **THEN** they see "platform" only, and the person they can't see is dropped from the filter without a message

#### Scenario: Admin group filter
- **WHEN** an admin selects "All groups"
- **THEN** a Group filter appears with "All groups" and each group's name

#### Scenario: No external metrics button
- **WHEN** any user opens any metrics tab
- **THEN** the header shows range, Refresh and scope and no "Open full metrics" button

#### Scenario: People has no Me
- **WHEN** a member opens People after using scope "Me" on Usage
- **THEN** People shows "platform" at once, without a scope row, and Usage still shows "Me" afterwards

#### Scenario: Admin on People
- **WHEN** an admin opens People
- **THEN** the scope offers "My group (platform)" and "All groups" only

### Requirement: One chart style on the metrics tabs
Every time-series chart on the metrics tabs SHALL use one shared style (the shadcn/ui chart on Recharts, themed by tokens: same axes, gridlines, font, legend below and tooltip), one unit per axis and time ticks in the reader's time zone.

#### Scenario: Latency axis in seconds
- **WHEN** the Performance tab shows latencies of a few seconds
- **THEN** every tick on that axis is in seconds ("0.0 s", "1.0 s"), never "0 ms", and time ticks read like "15:00" or "Nov 20"

#### Scenario: Sparse and empty series
- **WHEN** a series has a single value in the range
- **THEN** it is drawn as a visible point
- **AND** a chart without any value says "Not enough data yet"

### Requirement: Metrics tabs content
Four pages SHALL render the KPIs from the KPI API (usage-kpis) for the chosen scope and range: Usage (requests, tokens, cost at
list price and cached input over time, token types, whose tokens (its rows add up to the total), models, busiest times), Performance (success rate, errors by
cause, latency, first token, speed, account kept, by model), Accounts (usage per window, value this month, status) and People.
The KPI data comes from KeyConnect's `request_events` only. They are the only metrics interface for members and admins. Old
addresses (`/metrics/cost`, `/metrics/reliability`) SHALL open the page that holds their content.
All four pages SHALL have a Models filter and, except for scope "Me", a People filter: a searchable list with a tick per row that stays
open while ticking. The choice stays while moving between the pages and is part of the address; another scope or group clears People.
On Usage the legend and the models table have the same ticks, and the chart switches between Cost, Tokens and Requests.

#### Scenario: Several models ticked
- **WHEN** the user ticks "claude-sonnet-4-5" and "gpt-5.1" in the list, the legend or the table and opens Performance
- **THEN** both pages count only these two models, and the button reads "2 models"

#### Scenario: Tokens instead of cost
- **WHEN** the user chooses "Tokens" on the Usage chart
- **THEN** the chart and "Whose tokens" show tokens for the same time, people and models

#### Scenario: Provider shared with all groups
- **WHEN** Bob's requests were answered by a provider shared with all groups
- **THEN** "Whose tokens" counts them as "Shared with all groups"; what no row names is "Everything else"

#### Scenario: Filters match nothing
- **WHEN** no request or account matches the filters
- **THEN** the page says "Nothing matches these filters" and offers "Clear filters"

#### Scenario: People with scope Me
- **WHEN** the user used scope "Me" on another tab and opens People
- **THEN** People shows the people of My group at once, with no "Me" choice and no "Switch to your group" page

#### Scenario: People lists members without requests
- **WHEN** the user opens People with scope "My group" and the group has a member with no requests in the range and a member who never signed in
- **THEN** each member has a row; a member without requests shows "No requests in this range" under the name and dashes instead of zeros, and a member who never signed in shows "Not signed in yet" there
- **AND** the empty state appears only when the group has no members

#### Scenario: Failover hidden without retry
- **WHEN** the deployment runs without the retry option and the user opens Performance
- **THEN** the tab shows no failover count

### Requirement: Model insight in the Performance tab
Performance SHALL be built like Usage: cards for whole answer, first token, output speed and success rate (with errors and the ones saved
by another account) choose what one large chart shows, per model or as typical and slowest 5% of all models, and errors by cause. Below it,
"Compare models" SHALL have a model selector and three graphs with one dot per model, best always top left: first token against output
speed, whole answer against intelligence, and price against intelligence. Speeds are KeyConnect's own measurements, intelligence and
prices come from Artificial Analysis. At most five models are drawn, each in the colour it has on Usage, and ticking models there changes the Models filter. Artificial
Analysis' numbers SHALL carry the attribution link and MUST be left out when there are none. The table SHALL show the caller's room on
each account of their group that serves the model.

#### Scenario: Fastest model first
- **WHEN** a member opens Performance and `anthropic/claude-haiku-4-5` answers fastest
- **THEN** its dot is the furthest left in "Smart or fast", and pointing at it shows its name and both values

#### Scenario: Two models compared
- **WHEN** the user ticks two models in the selector or the legend of "Compare models"
- **THEN** every number and graph of the page counts only these two, and the others can still be ticked

#### Scenario: Model row with insight
- **WHEN** `anthropic/claude-sonnet-4-5` is served by 2 accounts where the member has 30% and 15% room
- **THEN** its table row shows both figures

### Requirement: Metrics tabs load within the KPI budget
Each metrics tab SHALL get its KPI data within the KPI API budget (usage-kpis): p95 under 500 ms for scope My group and range 30d with 1 million `request_events` rows.

#### Scenario: Group scope over 30 days
- **WHEN** 1 million `request_events` rows exist and members open Usage with scope My group and range 30d repeatedly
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
- **WHEN** a member keeps Usage open and visible for 2 minutes while requests come in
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
- **WHEN** Usage refreshes while the user has scrolled down and Refresh has focus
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
Keycloak's login page SHALL use the KeyConnect theme under `/auth`: a brand panel with "One team. Every AI subscription.", a short description, an app screenshot matching the theme and animated quota bars, beside a "Sign in" form (Email with passkey autofill, Password with show toggle, Keep me signed in, "Use a passkey", one button per configured identity provider) and a theme button, with the KeyConnect favicon. On small screens the panels stack.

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
Only for an admin whose second check is due (web-security "Admins confirm a second check once per period"), the theme
SHALL show "Two-step verification" with a 6-digit "Verification code" field, "Verify and sign in", "Use a different
account" and "Use a passkey". An invalid code MUST show "Enter the 6-digit code." with focus on the field. Members
SHALL never see this page.

#### Scenario: Short code
- **WHEN** an admin enters 12345 and submits
- **THEN** the page shows "Enter the 6-digit code." and focus returns to the code field

#### Scenario: Member never sees the step
- **WHEN** a member signs in with a password
- **THEN** the web client opens with no "Two-step verification" page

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

### Requirement: Last use of an API key
"Last used" of an API key SHALL be the start of its latest request, at most one minute behind, taken from the recorded
request events with at most one write per key and minute. A key without requests SHALL read "Never".

#### Scenario: Key used
- **WHEN** Ana sends a request with her key "laptop"
- **THEN** API access shows today's time as "Last used" for "laptop"

### Requirement: Every table sorts and filters by column
Every table in the web client and the plugin SHALL use one table component. A click on a heading SHALL sort by it; a funnel beside
it SHALL filter that column by the kind of its values: text, a list to pick from, a number range or a time. Action columns have
neither. While filters are on, the table SHALL say "2 of 5 shown" with "Clear filters".

#### Scenario: On a phone
- **WHEN** Ana opens People on a 375 px wide screen
- **THEN** "Sort by" and "Filter" sit above the rows, because the headings are hidden

#### Scenario: Audit log
- **WHEN** a realm admin opens the plugin's audit log
- **THEN** its headings sort, and its filters stay above the table, because they search the whole year on the server

#### Scenario: Sort and filter People
- **WHEN** Ana sorts People by Cost and sets Requests from 400
- **THEN** only people with 400 requests or more are listed, ordered by cost, with "2 of 5 shown" and "Clear filters"

#### Scenario: Numbers as people type them
- **WHEN** Ana types "10k" as the lower end for Tokens
- **THEN** rows under 10,000 tokens are hidden

#### Scenario: Row action still works
- **WHEN** Ana filters Members and selects Remove in a row
- **THEN** that person's removal is asked, and the filter stays

### Requirement: New numbers replace old ones in place
Changing the time range, scope or group on a metrics page SHALL keep the page as it is until the new numbers are there and then
change them in place: no skeleton, no flash, and sorting, filters and scroll stay. Only a slow answer SHALL dim the old numbers.

#### Scenario: Other time range
- **WHEN** Ana has People sorted by cost and switches from 24h to 7d
- **THEN** the same rows show the 7-day numbers, still sorted by cost, and no loading placeholder appears

#### Scenario: Two quick changes
- **WHEN** Ana selects 7d and right after 30d
- **THEN** only the 30-day numbers are shown, whichever answer comes last

### Requirement: My group in three pages
My group SHALL have Members (people, invite links, a link to the group's activity), Accounts (group accounts, members' accounts,
gifts and asks) and Sharing rules (the spare order with "Who answers", and the limits).

#### Scenario: Old address
- **WHEN** Ana opens a bookmark of `/group/order`
- **THEN** Sharing rules opens

### Requirement: One visual system
The sign-in page, web client, LiteLLM plugin and desktop app SHALL use the same design tokens, brand mark and icon set, as
`ui-contract.md` and the written style in the `keyconnect-design` skill describe them. The key mark SHALL head every sidebar and window.
Amber SHALL fill only the mark, the main action, the current page, focus, counts that wait for the user and small
underlined text links.

#### Scenario: From sign-in to the plugin
- **WHEN** a realm admin signs in and opens KeyConnect in the LiteLLM admin site
- **THEN** the key mark, colours, type and buttons are the same as on the sign-in page

#### Scenario: A token changes
- **WHEN** a colour is changed in one surface's `tokens.css` only
- **THEN** the release tests fail

### Requirement: Pages use few words
A page SHALL introduce itself with at most one sentence of 80 characters, and SHALL NOT show text that explains how to click
or repeats a label. Longer help SHALL be in the user docs.

#### Scenario: Accounts page
- **WHEN** a realm admin opens Accounts
- **THEN** the introduction is "Every connected account, by provider."

### Requirement: Group admin pages stay quiet and read plainly
Group admin pages and the join page SHALL NOT announce an edit the page already shows, SHALL update a dialog in place when it changes step, and SHALL use plain words with no ids, status codes or sort keys.

#### Scenario: Default limit changed
- **WHEN** Ana picks another default limit
- **THEN** the select shows it and no notification appears

#### Scenario: Invite dialog fills in place
- **WHEN** Ana selects "Invite person"
- **THEN** the dialog opens at once, the link appears inside it, and the dialog does not animate again

#### Scenario: Phone row action and dialog
- **WHEN** Ana uses a row action or a dialog on a 375 px wide screen
- **THEN** the action sits under the row text at least 44 px tall, the dialog's buttons stay in view while its body scrolls, and an email address in the dialog never breaks mid-word

#### Scenario: Preview with no account
- **WHEN** no account can answer in the preview
- **THEN** it says the person would be told there is no room, without a status code

#### Scenario: Activity names what changed
- **WHEN** a realm admin lowers platform's highest limit to 60% and Ana opens Activity
- **THEN** the row says "Highest limit 80%" and "Highest limit 60%", the words of the Sharing rules page, and lists no rule that stayed the same

#### Scenario: Two admins change the rules
- **WHEN** Ana saves an order that Ben changed meanwhile
- **THEN** the page says "Someone else changed the rules" and offers "Reload", which shows Ben's values; Ana's next save works

### Requirement: Dialogs keep the focus
While a dialog or drawer of the web client or the plugin is open, Tab SHALL stay inside it, also inside LiteLLM's frame, and Escape SHALL
close it from anywhere in it. After closing, the focus SHALL be on the control that opened it, also when the page was drawn again
meanwhile, or on the page when that control is gone.

#### Scenario: Escape from a drawer
- **WHEN** a realm admin opens Bob on the People page with the keyboard, presses Tab past the last button and then Escape
- **THEN** the focus went round inside the drawer, the drawer is closed and Bob's name has the focus

### Requirement: Every page works with every data set
Every page of the web client and the plugin SHALL open without a script error, without "undefined", "null" or "NaN" in a text and
without scrolling sideways at 390, 768 and 1440 px, light and dark: on an empty server, with accounts nobody owns, with 60 people and
with very long names. A count of one SHALL read "1 model", not "1 models".

#### Scenario: Accounts without an owner
- **WHEN** a group has only group accounts and providers shared with all groups
- **THEN** every page opens and names the group or "shared with all groups" where an owner would stand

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

### Requirement: The phone menu behaves like a dialog
On a phone the open menu of the web client and of the plugin SHALL keep Tab inside it. Escape and a tap beside it SHALL close it, and the
focus SHALL return to the menu button. While it is closed, Tab SHALL NOT reach its links.

#### Scenario: Keyboard at 390 px
- **WHEN** a person opens the menu, presses Tab past its last link and then Escape
- **THEN** the focus went round inside the menu, the menu is closed and the menu button has the focus
