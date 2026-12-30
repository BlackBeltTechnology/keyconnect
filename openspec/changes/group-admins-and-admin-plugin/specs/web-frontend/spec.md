# Spec Delta

## MODIFIED Requirements

### Requirement: One chart style on the metrics tabs
Every time-series chart on the metrics tabs SHALL use one shared style (the shadcn/ui chart on Recharts, themed by tokens: same axes, gridlines, font, legend below and tooltip), one unit per axis and time ticks in the reader's time zone.

#### Scenario: Latency axis in seconds
- **WHEN** the Performance tab shows latencies of a few seconds
- **THEN** every tick on that axis is in seconds ("0.0 s", "1.0 s"), never "0 ms", and time ticks read like "15:00" or "Nov 20"

#### Scenario: Sparse and empty series
- **WHEN** a series has a single value in the range
- **THEN** it is drawn as a visible point
- **AND** a chart without any value says "Not enough data yet"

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

## ADDED Requirements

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

## MODIFIED Requirements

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

## REMOVED Requirements

### Requirement: Linux signature verification on the download page
**Reason**: user decision: checksums, keys and verify commands are not something the people on this page need; the desktop
app checks its own updates.
**Migration**: the server still serves `SHA256SUMS`, the public key and the `.asc` files under `/updates/<version>/`; the
commands are in `docs/members/desktop-app.md` and `docs/deploy.md`.
