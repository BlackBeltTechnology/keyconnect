# Desktop app

The desktop app lives in your menu bar or system tray. You use it to connect subscription accounts, share them and answer asks.

The app holds no API keys and sets up no tools. Do that in the [web workspace](api-keys.md).

## Download and install

1. Sign in to the web workspace and open **Desktop app**. The page selects your operating system.
2. Click **Download for <OS>**.
3. Install the app. On macOS, drag KeyConnect to Applications. On Linux, see [Start it on Linux](#start-it-on-linux).
4. Open the app, check the server name and click **Sign in**. Your browser opens. After the sign-in, the app is connected.

Keep the file name your browser gives the download, for example `KeyConnect-0.5.0-arm64@kc.example.com.dmg`. It ends in your server's address. The app reads it on its first start, so you don't have to type the address.

| OS | Files |
|---|---|
| macOS | Apple silicon (arm64) and Intel (x64) `.dmg` |
| Windows | x64 and ARM64 `Setup.exe`, and a portable `.zip` |
| Linux | x86_64 and arm64 AppImage and `.deb` |

Pick your system at the top and select **Download**. Other files are further down, closed until you select them. **All downloads** lists every installer of the current version with its size. On macOS the page offers the Apple silicon `.dmg` first. Choose the Intel `.dmg` if you have an Intel Mac. If your system is not macOS, Windows or Linux, the page shows a "not available for this device" note.

### Start it on Linux

The page offers two files. On Debian and Ubuntu, take the `.deb`: open it and click **Install**. The AppImage runs on any Linux:

1. Right-click the file and choose **Properties**.
2. Allow it to run as a program. The switch has a different name on each desktop, for example **Executable as Program**.
3. Double-click the file.

In a terminal, `chmod +x <file>` does the same.

??? note "Check a file you downloaded (optional)"
    Your server also has the checksums and, for a signed release, the Linux signatures. Replace `<version>` with the
    version shown on the page and `<file>` with the file you downloaded. Run this in the download folder.

    Linux:

    ```bash
    curl -O https://<server>/updates/<version>/SHA256SUMS
    sha256sum "<file>" | cut -d' ' -f1 | grep -f - SHA256SUMS
    ```

    macOS:

    ```bash
    curl -O https://<server>/updates/<version>/SHA256SUMS
    shasum -a 256 "<file>" | cut -d' ' -f1 | grep -f - SHA256SUMS
    ```

    Windows (PowerShell):

    ```powershell
    curl.exe -O https://<server>/updates/<version>/SHA256SUMS
    Select-String (Get-FileHash "<file>").Hash SHA256SUMS
    ```

    The file is good when one line with its release name shows, for example `KeyConnect-0.5.0-arm64.dmg`. The name has
    no server address: the file is the same for every server. When nothing shows, delete the file and download it again.

### Updates

| Install | Updates |
|---|---|
| macOS, Windows, AppImage | Automatic, from your server |
| `.deb` | The app shows "Update available, download from the Desktop app page". Download the new version from that page. |

## Set up the app

On the first start the app shows "Sign in to KeyConnect" with your server's name.

1. Check the server name. It must be the address of your web workspace.
2. Click **Sign in**.
3. Sign in in the browser that opens. A passkey works. See [Signing in with a passkey](../passkeys.md). If you are still signed in to the web workspace, the browser may not ask again.

The app then shows "Setup done. KeyConnect is in the menu bar." and "Connected" (on Windows and Linux: "in the system tray"). While you sign in, it shows "Finish in your browser". Click **Cancel** to stop. The browser says "You're signed in" when the app is signed in, else "Not signed in" with the reason.

When you start the app yourself, its panel opens. When it starts with your computer, it stays in the menu bar.

### If the app asks for the address

The app asks "Connect to your server" when the installer had no address in its name, for example because you downloaded it from GitHub or renamed it. To use a different server, click **Other server**. If you quit the app before the sign-in is done, it still has the address at the next start.

=== "Open in app link"

    1. On the **Desktop app** page, click **Open in app**.
    2. The app opens and asks "Connect to <host>?". Check the host name.
    3. Click **Connect** and sign in in the browser.

    The link carries the server address and a short code that lets the app see whether you are the person signed in
    there. It carries no name, email, password or token.

    On Linux, start the AppImage once before you use a link: the app then registers itself for `keyconnect://`
    links. It needs the `xdg-utils` package, which desktop systems have. If you move the AppImage, start it once from
    its new place.

=== "Type the address"

    1. Type your server address, for example `keyconnect.example.com`.
    2. Click **Continue**, then **Sign in**.

    The app adds `https://` if you leave it out. It refuses `http://` addresses. It keeps the port and drops any path.

### If the app cannot use the address

| The app says | What to do |
|---|---|
| Address not found | Check the spelling and your internet connection. |
| The server does not answer | Check the address and port, or try again later. You may need your company's VPN. |
| This computer does not trust the server's certificate | Ask the people who run the server. They may have to give you their certificate. |
| There is no KeyConnect server at this address | Take the address from your team's KeyConnect website. |
| This server uses another address | Same: take the address from the website. |
| The server has a problem (error …) | Try again later. |

If a KeyConnect server runs on your own computer at `kc.localhost`, the app can show "KeyConnect on this computer" with **Use it**. **Use it** only fills the address field.

### Where the app looks for the address

Only on the first start, and only on your computer:

| System | The app looks at |
|---|---|
| Linux | The name of the AppImage, then the newest KeyConnect installer in your Downloads folder |
| Windows | The newest KeyConnect installer in your Downloads folder |
| macOS | The name of the open disk image, then the download address macOS recorded for the app |

The app only shows the address. It contacts the server when you click **Sign in**.

### Signing in

The app never sees your password.

On Linux the app stores your sign-in in the Secret Service keyring (gnome-keyring, KWallet). If no keyring is available or it is locked, you stay signed in but the app shows "Sign-in cannot be remembered on this computer" and you sign in again at each start. Unlock or install a keyring to fix this. When the keyring asks to be unlocked, the app waits up to a minute for your answer, then goes on without remembering. If the app stays on "Finish in your browser" after you signed in (version 0.4.0 on Ubuntu), update the app; a sign-in that fails inside the app now ends with "Sign-in did not finish because of an error in KeyConnect", and you can try again. If the browser link "Open in app" does nothing, reinstall the `.deb`: the launcher entry must pass the link to the app.

### Staying signed in

You sign in once. The app keeps your session alive by itself: it refreshes every account's session when it starts
and at least twice a day while it runs, also for accounts you are not using right now. A laptop that slept, a
server restart, an upgrade of the server, a network outage or a keychain that is still locked after you log in do not
sign you out: the footer shows "Reconnecting…" and the app carries on when the server answers again.
If your keychain was locked, unlock it: the app connects again by itself, also while it waits for a sign-in in the browser.

The app asks you to sign in again only when your session has really ended:

- you clicked **Sign out**, or revoked this device in the web client;
- an administrator suspended you;
- the app did not run for 90 days;
- the server was restored from a backup, or your server's address changed.

On Linux without a keyring the app cannot remember you between starts (see [Signing in](#signing-in)).

### Notifications and Open at login

You can change both in **Settings**, under **General**. **Run setup again** starts again with the server address.

## Use the popover

Click the KeyConnect key icon in the menu bar (system tray on Windows and Linux). On Ubuntu the icon opens a menu: choose **Open KeyConnect** and the panel opens under the icon. The popover has two tabs:

- **Accounts**: your own accounts, the gifts you receive and your queue.
- **Asks**: people you can ask, and the asks waiting for your answer. The tab shows the number of waiting asks.

The footer shows the connection state and the server:

| Footer | Meaning |
|---|---|
| Connected · <host> | The app reached the server in the last minute. Your data is up to date. |
| Reconnecting… · <host> | The app has not reached the server for a minute. It keeps trying on its own. |
| Signed out | The app has no session. |

If the live update stream drops, the app checks the server every 60 seconds and reconnects on its own, so the
footer still says "Connected". If it often says "Reconnecting…" while the web client works, ask your administrator
to check the edge (see [The app says Reconnecting](../deploy.md#the-app-says-reconnecting)).

Right-click the icon for the menu: **People asking you**, **Ask for tokens…**, **Connect an account…**, **Open metrics**, **API access**, **Settings…** and **Quit KeyConnect**.

## Connect a subscription account

1. Click **Connect**.
2. Search for a provider, or pick one under **Sign in with your plan** or **Use an API key**.
3. Optional: enter a **Name**. The default is the provider name, such as "Claude" or "Claude 2".
4. Follow the sign-in.

=== "Claude, ChatGPT, Gemini, Kimi"

    The app opens your browser. Sign in with the provider. The app passes the result to KeyConnect.

    If you already have an account with the same provider, sign out of the provider's site in your browser first, or use a private window or another browser profile. Click **Copy sign-in link** to open the link in another window.

=== "GitHub Copilot"

    The app shows a code and a link. Click **Copy and open**, then enter the code on the provider's page.

=== "API key"

    Pick the provider and paste the key. For pay-per-token keys, also enter a weekly budget in whole dollars from $1 to $100,000. For your own server, enter its address and its prices per 1 million tokens (0 if it costs nothing). If something is missing, what you typed stays.

    Z.ai has two entries. **Z.ai GLM Coding Plan** is for the key of a coding plan: you share a percentage of the plan.
    **Z.ai API** is for a pay-per-use key: you share a weekly budget. KeyConnect refuses a key without a plan in the
    plan entry and tells you to connect it as Z.ai API.

    If you connected a pay-per-use Z.ai key as a plan before, connect it again as **Z.ai API**.

When the connection works, the app shows "Connected as '<name>' (<email>). Not shared until you choose."

!!! note "Your login stays on the server"
    KeyConnect stores the login on the server, never on your computer. A new account starts with sharing off.

If the app shows "Not connected", read the message and click **Try again**. "<provider> accepted the key but says it
has no credit left" means the key is right and its balance is empty: add credit on the provider's site first. KeyConnect reads the usage of a Z.ai, Kimi or Gemini plan after you connect it and every 15 minutes, so the app can show it and others can use it. The same provider account can be connected only once. If a port is busy, the app shows "Port N is in use by another program" and may offer **Use a code instead**.

To rename an account, click the rename button on its card, type the name and press Enter or click elsewhere. Escape cancels. To remove it, expand the card and click **Disconnect**.

!!! note "The app saves as you go"
    There is no Save button in the app. Switches and sliders save when you let go, text fields (account name, plan fee, device name) when you press Enter or leave the field, and the device name also one second after you stop typing. A quiet "Saved" shows next to the control. If a change cannot be saved, the control goes back to its stored value and the reason shows next to it. Closing the popover never loses a saved change.

## When an account shows "Refresh failing"

KeyConnect keeps each login alive by refreshing its token on the server. An account shows "refresh failing" when refreshes keep failing, for example during a provider outage. KeyConnect does not use the account while it is in this state. Other people cannot ask for it and see "Not available right now".

The account leaves this state on the next successful refresh.

While refreshes fail, the row keeps the last known usage: the percent left and the bars stay, dimmed, with "Last known 2 h ago". A reset that has passed since then reads "New tokens arrived".

A long outage never asks you to sign in: the account stays "refresh failing" and KeyConnect keeps retrying at least every 15 minutes. KeyConnect never disconnects an account by itself; only you, a group admin (for a group account) or an administrator can. If something outside KeyConnect removes an account, it shows **Paused by an admin** and keeps its login.

You get a notification for "refresh failing", "expiring soon" and "needs login" when **A login is about to expire** is on.

## Sign in again

If the provider has revoked the login, the account row shows **Signed out** and a **Sign in again** button under the account name. You don't need to open the row. Other members see "<owner> needs to sign in again". The last known usage stays on the row, dimmed, with "Last known <time> ago".

1. Click **Sign in again**. The sheet "Sign in again to <account name>" opens, the same one as for Connect.
2. Sign in with the same provider account in the browser that opens. If you use another browser account, **Copy sign-in link** opens the sign-in in a private window. Providers that use a code, such as GitHub Copilot, show a code with **Copy and open** instead.
3. When it is done, the sheet closes and "Signed in again. Sharing and gifts are unchanged." shows. Your sharing settings and gifts stay as they were.

If you sign in with a different provider account, the sheet shows "Not signed in" and "This is a different account; connect it as a new account". The account keeps its old login. Click **Try again** to sign in with the right account, or use **Connect** to add the other one as a new account. **Cancel** closes the sheet and changes nothing.

Clicking the "needs login" notification opens the same sheet. **Disconnect** is still inside the opened row.

## Finish a sign-in started on the website

Admins and group admins connect shared accounts on the website. For Claude and Gemini the website hands the sign-in to this app, which asks "Sign in to <provider>?" and shows the account, the group and the server.

1. Click **Continue** only if you just started this sign-in yourself. Otherwise click **Cancel**: nothing is opened.
2. Sign in with the provider in the browser that opens. The website finishes by itself.

If someone else started the sign-in, the app says so and opens nothing. A link to another server you use asks "Switch to <host>?" first. A link to a server you never used here is refused. The link works once and for 10 minutes.

## Switch server or account

The app uses one account at a time. Open **Settings** to see your accounts. Each row shows your name and the server's host. Click a row to switch to it. A row that shows **Sign in** needs a new browser sign-in.

To add an account:

1. Open **Settings** and click **Add account**.
2. To use a different server, click **Other server** and type its address.
3. Click **Sign in**.

If you open an **Open in app** link for another server, the app asks "Switch to <host>?". Click **Switch** to go on, or **No** to stay. Your current account stays active until the new sign-in is complete.

If the website is open for one person and the app for another, **Open in app** says so: "You're signed in as Nora here". Choose **Switch to Ben**, **Add account** if Ben is not in the app yet, or **Stay as Nora**.

To sign out, click **Sign out** in **Settings**. This ends this device's session.

## Related

- [For members](index.md)
- [Connect your tools](api-keys.md)
- [Share and ask for quota](sharing.md)
- [Signing in with a passkey](../passkeys.md)
- [For group admins](../group-admins/index.md)
