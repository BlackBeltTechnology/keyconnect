# Signing in with a passkey

A passkey is the quickest way to sign in to KeyConnect: no password and no code. Your device unlocks it with your
fingerprint, face or screen lock. A passkey sign-in also counts as the second factor, so it opens the admin sites
(`gateway.<domain>`, `kcadmin.<domain>`) too.

## Add a passkey

- **After signing in with your password.** Until you have a passkey, KeyConnect offers "Add a passkey" right after
  each sign-in with email and password. Click **Add a passkey** and confirm on your device, or **Not now** to go on
  (it is offered again next time).
- **At any time.** In the web client, open the account area at the bottom of the sidebar and click
  **Add a passkey**. If your sign-in is older than 5 minutes, Keycloak asks for it again first. You can add one
  passkey per device or password manager.

## Sign in with a passkey

On the sign-in page, pick your passkey from the suggestions of the Email field, or click **Use a passkey**. The
desktop app signs in through your browser, so the same passkey works there.

Email and password (plus the code from your authenticator app, if you set one up) always stay available, for
example on a device without your passkey. To remove a passkey (a lost device), ask an admin: Keycloak console
(`kcadmin.<domain>`) → Users → your user → Credentials.
