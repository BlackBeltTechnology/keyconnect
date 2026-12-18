## MODIFIED Requirements

### Requirement: Sign in with /login keyconnect
The "KeyConnect" sign-in SHALL ask for the server address (an empty answer takes `KEYCONNECT_BASE_URL`), then offer two
ways through one select prompt: "Sign in with the browser" (first, the default) and "Paste an API key". The browser way
SHALL use the server's device sign-in ("Device sign-in creates a named API key"): it reports the verification address
and user code through pi's device-code callback, polls until the user approves, and receives a new API key named after
the computer. The paste way SHALL ask for an API key from the server's API access page. Both SHALL check the key with
`GET /v1/models` before storing anything and SHALL store key and address as one `keyconnect` credential that pi never
refreshes. The sign-in SHALL use only pi's OAuth login callbacks (`onSelect`, `onPrompt`, `onDeviceCode`,
`onProgress`, `signal`), SHALL NOT open a browser or a local listener itself, and SHALL NOT use `onAuth` with a
non-`https:` URL, so pi's `/login`, the pi-agent-dashboard package sign-in (select, secret, device_code steps) and
headless terminals all work the same way.

#### Scenario: Browser sign-in
- **WHEN** the user runs `/login keyconnect`, picks "KeyConnect", enters `https://kc.example.com`, picks "Sign in with the browser", opens the shown address, signs in and approves "pi on work-laptop"
- **THEN** pi shows "Signed in to KeyConnect at https://kc.example.com", stores a new key named "pi on work-laptop" with the address, and the key is listed on the user's API access page

#### Scenario: Signed in
- **WHEN** the user picks "Paste an API key" and pastes a key from the API access page
- **THEN** pi shows "Signed in to KeyConnect at https://kc.example.com", stores key and address, and lists the user's models after the next model refresh

#### Scenario: Sign-in in the pi-agent-dashboard
- **WHEN** the user starts the KeyConnect package sign-in from the dashboard's provider page
- **THEN** the dashboard shows the address and server questions, the method select and then the device code with its link, and stores the credential when the user approves, with no KeyConnect-specific dashboard code

#### Scenario: Approval denied or expired
- **WHEN** the user clicks "Deny" on the approval page, or the code expires after 10 minutes
- **THEN** the sign-in ends with "KeyConnect sign-in was not approved." or "The KeyConnect code expired. Run /login keyconnect again." and nothing is stored

#### Scenario: Key refused
- **WHEN** `GET /v1/models` answers HTTP 401 for the pasted key
- **THEN** the sign-in ends with "KeyConnect refused the key. Create a new key on the API access page." and nothing is stored

#### Scenario: Not a KeyConnect server
- **WHEN** the address is unreachable, refuses TLS or does not answer `/v1/models` as KeyConnect
- **THEN** the sign-in ends with "No KeyConnect server at <address>" and nothing is stored

#### Scenario: Cancelled sign-in
- **WHEN** the user cancels or aborts the sign-in while the device code is shown
- **THEN** polling stops, nothing is stored, and the pending approval on the server expires unused

#### Scenario: Generic API key method
- **WHEN** the user picks pi's generic "API key" method instead
- **THEN** pi stores the key without an address, which works only with `KEYCONNECT_BASE_URL`

## ADDED Requirements

### Requirement: Device sign-in creates a named API key
The server SHALL offer a device sign-in for tools: `POST /api/device/start` returns a user code, the verification
address `<server>/device` and a 10-minute expiry; `POST /api/device/poll` answers "pending", "denied", "expired" or,
once, the new key. After the approval the next poll SHALL receive one API key named "<client> on <device>" for the user
in their home group, created then through the API access page's key path and audited.

#### Scenario: Approve
- **WHEN** Ana opens `https://kc.example.com/device`, signs in, types code "WDJB-MJHT" from pi, sees "pi on work-laptop" and clicks Approve
- **THEN** the next poll returns a new key named "pi on work-laptop", a second poll answers "expired", and the audit log has "API key created (device sign-in)"

#### Scenario: Abandoned approval
- **WHEN** Ana approves a code and the tool never polls again
- **THEN** no key is created, and the code expires after 10 minutes

#### Scenario: Name already taken
- **WHEN** Ana already has a key "pi on work-laptop" and approves another sign-in from that computer
- **THEN** the new key is named "pi on work-laptop (2)"

#### Scenario: Verification address on another host
- **WHEN** a server's start answer names a verification address on another host
- **THEN** pi shows `<server>/device` instead

#### Scenario: Member without a group
- **WHEN** a signed-in user without a home group opens the verification page
- **THEN** the page says "You need an invite to join KeyConnect. Ask a group admin for an invite link." and no key is created

#### Scenario: Local server
- **WHEN** pi signs in to `http://localhost:8480`
- **THEN** the verification address is `http://localhost:8480/device`

### Requirement: Device approval resists phishing
On the verification page the person SHALL type the code shown in their tool (a link never fills it in), the page SHALL
say "Only approve if you started this sign-in yourself, in a tool on your own computer" and show when and from which IP
address the request started, and Approve SHALL be a CSRF-protected browser write.

#### Scenario: Link from someone else
- **WHEN** an attacker sends Ana a link `https://kc.example.com/device?code=WDJB-MJHT`
- **THEN** the page does not fill in the code, shows the warning, and approving needs the code typed from Ana's own tool

### Requirement: Device codes are single-use and hard to guess
Device and user codes SHALL be random, single-use and valid 10 minutes; only their hashes are stored. Code entry SHALL
be rate limited per address.

#### Scenario: Guessing codes
- **WHEN** one address submits 10 wrong codes within a minute
- **THEN** further attempts from it answer HTTP 429 with `Retry-After`
