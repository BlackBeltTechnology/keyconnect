# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Open in app carries only the server address`
- TO: `### Requirement: Open in app carries no credential and names nobody`

## MODIFIED Requirements

### Requirement: Open in app carries no credential and names nobody
"Open in app" SHALL open `keyconnect://open?server=<server URL>&who=<code>` carrying only the server address and a short code of who is signed in on the website: the first 12 hex digits of SHA-256 over server address and random user id. It MUST NOT carry a token, sign-in code, name, email or user id, and the app SHALL use the code only to compare it with its own accounts. On first use for a server the app SHALL show the server host and ask the user to confirm, then run its own Keycloak PKCE sign-in in the system browser. The app SHALL accept `/api/public/config` only if its issuer is `https://<same host>/auth/...`, the same origin as the server address, and SHALL refuse the server otherwise.

#### Scenario: Link carries no credential
- **WHEN** a user clicks "Open in app" on `https://keyconnect.example.com`
- **THEN** the opened link is `keyconnect://open?server=https://keyconnect.example.com&who=<12 hex digits>` with no other parameter

#### Scenario: First use asks to confirm the server
- **WHEN** the app receives the link for a server it has never used
- **THEN** it shows "keyconnect.example.com" and asks the user to confirm before signing in

#### Scenario: Sign-in after confirming
- **WHEN** the user confirms and already has a Keycloak session in the browser
- **THEN** the app runs its PKCE sign-in in the system browser and is signed in without entering a password

#### Scenario: Issuer on another origin
- **WHEN** `https://keyconnect.example.com/api/public/config` names issuer `https://login.evil.example/auth/realms/keyconnect`
- **THEN** the app refuses the server and starts no sign-in

## ADDED Requirements

### Requirement: Passkey offer after sign-up
After signing up on Keycloak's page a person SHALL be offered a passkey without typing the new password again; "Not now" SHALL
continue to where they were going. The page SHALL ask for no passkey name (browser, system and time make one) and SHALL NOT show
"Sign out from other devices". A sign-up SHALL count as one check (level 1), never as an admin's second check (level 2).

#### Scenario: Passkey added after sign-up
- **WHEN** a new person opens an invite link, signs up and clicks "Add a passkey"
- **THEN** they land signed in, in the group, without typing the new password again, and can sign in with only the passkey next time

#### Scenario: Existing install
- **WHEN** an install from before this change is updated
- **THEN** `realm-sync` gives its realm the new sign-up flow, and users, passwords and groups stay

#### Scenario: Sign-up is not a second check
- **WHEN** a sign-in that asks for level 2 goes through the sign-up page
- **THEN** Keycloak reports level 1 for it, and the admin site still asks for the second check

#### Scenario: Not now
- **WHEN** a new person clicks "Not now"
- **THEN** they land signed in on the page they came from

### Requirement: The website never becomes another person quietly
Keycloak keeps one session per browser. When a website session ended and Keycloak's session belongs to somebody else, the website MUST NOT
sign that person in silently: the sign-in page SHALL name them and offer a different account, and only a sign-in made there counts.

#### Scenario: Somebody signs in through the desktop app
- **WHEN** Ben is signed in on the website, Nora signs in through the desktop app in the same browser, and Ben goes on
- **THEN** the sign-in page shows Nora's account with "Enter your password to continue, or use a different account.", and Ben can sign in and lands where he was

### Requirement: An open page stays with its person
A page that was open for one person SHALL stop and say who is signed in now when the browser's session became another person's; nothing
done on it SHALL count as theirs. "Add a passkey" MUST check who Keycloak's session belongs to before the registration.

#### Scenario: Another tab signed in as somebody else
- **WHEN** a page still shows Ben and the browser's website session is Nora's now
- **THEN** a change made on that page is refused, and the next load shows "Nora Park is signed in now" with "Continue as Nora"

#### Scenario: Passkey for the wrong person
- **WHEN** Ben clicks "Add a passkey" while Keycloak's browser session is Nora's
- **THEN** no registration opens; the sign-in page asks first

### Requirement: Sign-in page shows its ways to sign in at once
The sign-in page SHALL show the password form and "Use a passkey" without scrolling at 860 x 790 and on phones from 375 x 667. Pages that
ask for a new password SHALL show the password rules before any error and mark the password fields as required.

#### Scenario: Small window
- **WHEN** the sign-in page opens in a window of 860 x 790
- **THEN** "Use a passkey" is visible without scrolling
