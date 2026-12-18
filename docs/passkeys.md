# Signing in

One check signs you in to KeyConnect: a **passkey** or your **password**, never both, and never a code. Members and
group admins are never asked for a second check or a 6-digit code.

A passkey is the quickest way: no password to type. Your device unlocks it with your fingerprint, face or screen lock.

## Add a passkey

- **After signing in with your password.** Until you have a passkey, KeyConnect offers "Add a passkey" right after
  a sign-in with email and password. Click **Add a passkey** and confirm on your device, or **Not now** to go on (it
  is offered again next time). Admins who use an authenticator app get no offer here, because Keycloak would ask for
  their code first; they use **Add a passkey** in the account area.
- **After signing in with a phone.** If you signed in with the QR code, KeyConnect offers **Add a passkey on this
  computer**. Accept it once, so your next sign-in on this computer needs no phone.
- **At any time.** In the web client, open the account area at the bottom of the sidebar and click
  **Add a passkey**. If your sign-in is older than 5 minutes, Keycloak asks for it again first. You can add one
  passkey per device or password manager.

## Sign in with a passkey

On the sign-in page, pick your passkey from the suggestions of the Email field, or click **Use a passkey**. The
desktop app signs in through your browser, so the same passkey works there.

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

## Lost your passkey or authenticator app

If you lost every passkey (or, as an admin, your authenticator app), select **Forgot password?** on the sign-in page
and follow the link in the email. Keycloak then asks you to add a passkey or set up an authenticator app on the new
device. When an admin sets up a new second check, every other realm admin gets an email (for example "Ana set up a new
second check") and the audit log records it, so a stolen mailbox cannot open the admin site unnoticed. To remove a passkey
from a lost device, ask an admin to sign you out and reset your sign-in; admins do this from the KeyConnect workspace.
