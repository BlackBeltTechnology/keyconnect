# Signing in

One check signs you in to KeyConnect: a **passkey** or your **password**, never both, and never a code. Members and
group admins are never asked for a second check or a 6-digit code.

A passkey is the quickest way: no password to type. Your device unlocks it with your fingerprint, face or screen lock.

## Add a passkey

- **When you create your account.** Right after you sign up, KeyConnect offers "Add a passkey". You do not type your new
  password again. Click **Add a passkey** and confirm on your device, or **Not now** to go on without one.
- **After signing in with your password.** Until you have a passkey, KeyConnect offers "Add a passkey" right after
  a sign-in with email and password. Click **Add a passkey** and confirm on your device, or **Not now** to go on.
  The offer comes at most once every 30 days. Admins who use an authenticator app get no offer here, because Keycloak would ask for
  their code first; they use **Add a passkey** in the account area.
- **After signing in with a phone.** If you signed in with the QR code, KeyConnect offers **Add a passkey on this
  computer**. Accept it once, so your next sign-in on this computer needs no phone.
- **At any time.** In the web client, open the account area at the bottom of the sidebar and click
  **Add a passkey**. If your sign-in is older than 5 minutes, Keycloak asks for it again first. You can add one
  passkey per device or password manager. It is named after your browser, system and the time, for example "Chrome on macOS, 30 Dec 2026, 14:05".

## Sign in with a passkey

On the sign-in page, pick your passkey from the suggestions of the Email field, or click **Use a passkey**. The
desktop app signs in through your browser, so the same passkey works there.

## Two people in one browser

A browser holds one KeyConnect sign-in at a time. If somebody else signs in there, for example through the desktop app,
your website session ends. The website does not switch to them by itself: the sign-in page shows their account and "Enter
your password to continue, or use a different account". Click **Use a different account** to sign in as yourself.

Passkeys in a password manager (for example KeePassXC, 1Password, iCloud Keychain or Google Password Manager) work too.
The password manager offers the passkey on the sign-in page.

Email and password always stay available, for example on a device without your passkey.

## Admins: the second check

Only realm admins have a second check, and only on the LiteLLM admin site (`gateway.<domain>`): a passkey, or an
authenticator-app code after a password. KeyConnect remembers when you last passed it and asks again at most once
every 30 days (the deploy setting `KEYCONNECT_ADMIN_CHECK_DAYS`, 1 to 90), in any browser:

- **Passkey:** signing in with your passkey is the second check. In a browser the admin site has not seen before,
  Keycloak may ask you to touch the passkey a second time once; it never asks for a password or a code.
- **Password:** the first time, Keycloak asks you to set up an authenticator app. The entry in the app is named
  **KeyConnect (&lt;domain&gt;)**, so several KeyConnect installs sit side by side in one app. You confirm the
  setup with one code. After that, a password sign-in to the admin site asks for one code about once a month, and in
  between none, also in a new browser.

## Lost your password, passkey or authenticator app

KeyConnect sends no reset mail, and the sign-in page has no **Forgot password?** link.

- **Members and group admins:** ask a realm admin for a temporary password. The realm admin opens you under **People** in the KeyConnect workspace and selects **Set a temporary password**. You choose your own password at the next sign-in.
- **Lost a device that has your passkey?** Tell a realm admin at once. They open you under **People** and select **Remove passkeys**. Every passkey stops working and you are signed out in all browsers and desktop apps. Then sign in with your password and add a new passkey.
- **Realm admins:** ask the server operator to run [`jobs admin-password`](get-started/first-admin.md#lost-password-or-second-check). With `--lost-second-check` it also removes your old passkeys and authenticator app, so you set up a new one.

When an admin sets up a new second check, the audit log records it. If SMTP is set up, every other realm admin also gets an email (for example "Ana set up a new second check").
