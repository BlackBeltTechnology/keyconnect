# Signing in with a passkey

A passkey is the quickest way to sign in to KeyConnect: no password and no code. Your device unlocks it with your
fingerprint, face or screen lock. A passkey sign-in also counts as the second factor, so it opens the admin sites
(`gateway.<domain>`) too.

KeyConnect uses passkeys only. It does not use one-time codes from an authenticator app. Admins need a passkey for the
admin sites.

## Add a passkey

- **After signing in with your password.** Until you have a passkey, KeyConnect offers "Add a passkey" right after
  each sign-in with email and password. Click **Add a passkey** and confirm on your device, or **Not now** to go on
  (it is offered again next time). Admins must add one before the admin sites open.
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

Email and password always stay available, for example on a device without your passkey. Email and password alone do not
open the admin sites.

## Lost your passkey

If you lost every passkey, select **Forgot password?** on the sign-in page and follow the link in the email. Keycloak
then asks you to add a passkey on the new device. To remove a passkey from a lost device, ask an admin to sign you
out and reset your sign-in; admins do this from the KeyConnect workspace.
