# For group admins

As a group admin, you add people to your group, invite users from other groups, keep your group's own accounts connected, set the order of your group's spare tokens, and read your group's sharing state and audit log.

!!! note "New in this release"
    The group admin role lets you run your own group in the web workspace without realm-wide rights.

You are a group admin of your home group. A realm admin appoints you on the Groups page. It applies to your home group only.

## What a group admin can and cannot do

| Can | Cannot |
|---|---|
| Add a new user to your group | Change anyone's home group |
| Invite an existing user as an ask-only member | Remove a member whose home group is yours |
| Withdraw a pending invite | Manage any other group, including groups where you are an ask-only member |
| Remove an ask-only member | Change realm-wide bounds, or any sharing bound except the default limit |
| Set your group's spare order | See credentials, provider emails or request content |
| Set the default limit for new accounts, within your realm admin's bounds | Change or stop a gift or an ask |
| Connect, sign in again, rename, limit, pause and disconnect your group's group accounts | Connect an account for another group, or share one with all groups |
| Read your group's accounts, gifts, asks and audit log | |

If you hold the role but do not have exactly one home group, every group admin page answers "Your account needs exactly one group". Ask a realm admin to fix your groups.

## Find your group pages

1. Sign in to the web workspace.
2. Look at the sidebar. Under **Metrics** you see the pages every member has.
3. Find the section named **My group · \<group\>**, for example **My group · platform**. It has five pages: **Members**, **Group accounts**, **Spare order**, **Sharing** and **Audit**.
4. Check the role label under your name. It reads **Group admin**.

!!! note
    Members without the role do not see the **My group** section.

## Members

Open **My group**, then **Members**. The page lists everyone in your group.

| Membership | Badge | What it means |
|---|---|---|
| Home member | **Home** | Your group is their home group. They use your group's accounts and spare tokens. |
| Ask-only member | **Ask-only** | They belong to another group, shown as "home: \<group\>". They can ask your members for tokens and your members can ask them. Their keys, accounts and gifts stay in their home group. |

The **Role** column shows **Group admin** or **Admin** for people who hold those roles, and **Member** for everyone else.

![The Members page: the member list with Home and Ask-only badges, and the Invitations table below it](../assets/screens/group-members.png){ loading=lazy }

*The Members page with the member list and the Invitations table.*

### Add a person

Select **Add person** to send an email invite into your group. Nobody creates an account and no temporary password is
made. The person signs up themselves, with a verified email, and then joins your group.

1. Select **Add person**.
2. Enter the person's email and select **Send invite**.
3. The invite is an email with a personal join link. It works only for that email address and expires after 7 days.
4. The person opens the link, signs in or signs up with that email, and joins your group as a home member.

!!! note "No mail server"
    If your realm does not send email, the dialog shows the personal join link once, with **Copy**. Give it to the
    person through a channel you trust. The link is not shown again; create a new invite if it was lost.

To bring in someone who already belongs to another group, use [Invite an existing user as ask-only](#invite-an-existing-user-as-ask-only).

If the person is already in your group, the dialog shows "Already in \<group\>". If they already have a pending invite, it shows the date the invite expires.

### Invite an existing user as ask-only

An invited user joins as an ask-only member. They keep their home group and everything in it.

1. Select **Add person**.
2. Enter the person's exact email and select **Continue**.
3. Check the details in **Invite \<Name\>?**.
4. Select **Send invitation**.

The person sees an invitation card at the top of every web workspace page, with **Join** and **No thanks**. Until they answer, they appear in the **Invitations** table as **Invited**.

| Status | Meaning |
|---|---|
| **Invited** | Waiting for an answer. Expires 7 days after you send it. |
| **Declined** | The person chose **No thanks**. You can invite them again after 24 hours. |
| **Expired** | Nobody answered within 7 days. |
| **Withdrawn** | You withdrew the invite. |

The person is a member only after they accept.

!!! note
    If the person has no home group yet, accepting sets one first: their only current group, or your group if they are in none. If they are in two or more groups without a valid home group, they cannot accept until a realm admin fixes their groups.

### Withdraw an invite

1. Find the person in the **Invitations** table. Their status is **Invited**.
2. Select **Withdraw**.

The status changes to **Withdrawn** and the person can no longer accept.

### Share an invite link

Use a link when you do not know the person's email, or to let several people join at once.

1. Open **My group > Members** and select **New invite link**.
2. Choose how long the link lasts. The longest is the realm maximum (7 days by default).
3. Choose how many people may use it: **1**, **5**, **10**, **25** or **No limit**.
4. Select **Create link**.
5. Select **Copy** and send the link.

KeyConnect shows the link once. Copy it before you close the dialog. The links list then shows each link with its time left and how many uses it has had, for example "Expires in 7 days, 0 of 10 used". A group can have up to 20 live links.

When someone opens the link:

- A signed-in person selects **Join** and is added at once.
- A signed-out person selects **Sign in to join**, signs in, and is brought back to the join page.
- A person without an account selects **Create an account**, signs up on the sign-in page with their own email, and is brought back to the join page to select **Join**.

A link adds people as plain members only. It never gives anyone a role. A person who is already a member does not use up a slot. An expired, revoked or used-up link shows "This invite link is invalid or has expired".

**To revoke a link**, select **Revoke** next to it. Anyone who has not joined yet can no longer use it. A realm admin can also revoke a link on the plugin's **Groups** page.

### Remove an ask-only member

1. Find the member in the member list. Their badge is **Ask-only**.
2. Select **Remove**.
3. Confirm with **Remove from \<group\>**.

The person stays in their home group. Gifts and asks between them and your group's members end now.

Home members show a lock icon instead of **Remove**. Only a realm admin can remove a home member.

## Group accounts

A group account belongs to your group, not to one person. Use it for a team key or a team subscription that everyone
in your group may use. KeyConnect uses it only through your group's spare tokens, after people's own accounts and
gifts, and up to the limit you set (100% by default).

Open **My group**, then **Group accounts**. The table lists each group account with its provider and plan, its status,
**Others stop at** (the limit), and **Managed by** (the admin who connected it). An account that needs a new sign-in
is listed first.

![The Group accounts page: Team Claude needs a new sign-in and shows Sign in again; two API keys below it](../assets/screens/group-accounts.png){ loading=lazy }

*The Group accounts page. "Sign in again" appears only on the account that needs it.*

### Connect an API key

1. Select **Connect account**.
2. Choose the provider, for example **OpenAI (API key)**.
3. Enter a **Name** that members will see, for example "Team OpenAI key".
4. Paste the **API key**. Some providers ask for a weekly budget in dollars as well.
5. Select **Connect**.

The account is connected at once, with **Others stop at 100%** and you as **Managed by**. KeyConnect checks the key
first: a key the provider refuses is not saved, and the dialog says why.

### Connect a subscription login

A subscription plan such as Claude Max, ChatGPT Plus or Pro, GitHub Copilot, Gemini or Kimi is a personal plan.

!!! warning "Provider terms"
    A personal plan used by a whole group may break the provider's terms and get the plan blocked. Only continue if
    your company's agreement with the provider allows it.

1. Select **Connect account** and choose the subscription, for example **Claude (subscription login)**.
2. Enter a **Name** and select **Continue**.
3. Read the warning, then select **Continue**. **Cancel** starts nothing.
4. Sign in to the provider. The web workspace does this in one of two ways:
    - **With a code** (GitHub Copilot, ChatGPT, Kimi): select **Open the sign-in page**, enter the code shown in
      the dialog, and come back. The dialog updates by itself when you are done.
    - **By pasting the address** (Claude, Gemini): select **Open the sign-in page**. After you sign in, the browser
      shows an address that does not load. Copy that address from the address bar, paste it into **Paste the
      address you end up on**, and select **Connect**.
5. The dialog reads "\<name\> is connected".

The sign-in page always opens in a new tab and is always an `https://` address. If the provider sends anything else,
the dialog says "The provider sent no safe sign-in page" and nothing opens.

You can also connect group accounts in the desktop app, which signs in with its usual browser login.

### Sign in again

When a group account needs a new sign-in, every group admin of your group gets "\<name\> needs to sign in again" in
the web workspace and the desktop app. The group's other accounts keep working meanwhile.

1. Open **My group > Group accounts**.
2. Select **Sign in again** on that account's row.
3. Sign in to the provider as in [Connect a subscription login](#connect-a-subscription-login), step 4.

The first admin who finishes fixes it for everyone. The status returns to **Active**.

### Change a group account

Each change saves on its own and is written to the audit log with you as the actor.

| To | Do this |
|---|---|
| Change the limit | Choose a value in **Others stop at**, from 10% to 100%. |
| Stop it for a while | Select **Pause**. New requests stop using it at once. Select **Resume** to use it again. |
| Rename it | Select **Rename**, enter the new name, then **Save name**. |
| Remove it | Select **Disconnect** and confirm. Your group's spare tokens stop using it now, and conversations on it move to another account. |

If a realm admin paused the account in the plugin, **Resume** answers "A realm admin paused this account." Ask a
realm admin. Realm admins see your group accounts in the plugin as "Group account · \<group\> · managed by \<name\>"
and can pause, resume or disconnect them there; connecting one stays with you, on this page.

Members cannot change group accounts.

## Spare order

The spare order decides which shared account KeyConnect uses first when someone in your group has run out of their own accounts and gifts. It only ranks accounts that still have room for that person. It never lets anyone go past an owner's limit.

To serve a new conversation, KeyConnect tries these sources in turn:

1. The person's own accounts.
2. Gifts they received.
3. Your group's spare tokens, in the order you set here.

![The Spare order page: two sort keys on the left, the preview on the right](../assets/screens/group-order.png){ loading=lazy }

*The Spare order page. The preview shows Derek's Claude Pro account serving Bob's next conversation.*

### The default order

Until you save an order, your group uses the realm default:

1. **Resets first**, earliest first.
2. **Most room left**, most first.

Two tie-breakers always follow your order and you cannot change them: fewest ongoing conversations, then the account name. The page shows them as "Ties after that: fewest ongoing conversations, then the account name."

### Build an order

The editor has two parts.

**1 Try first** is an optional list of people whose accounts KeyConnect tries before anything else.

1. Select **Add a person…** and choose a home member.
2. Use the up and down arrows to reorder the list. The person higher up is tried first.
3. Each row says **Shares \<accounts\>**, or **Shares no account, so this changes nothing** when that person shares no account with the group.
4. Use the **x** button to take a person off the list.

If your realm admin does not allow this part for your group, the list is locked with "Not allowed in this group. A realm admin can allow it."

**2 Sort the accounts by** (or **Then sort everyone else's accounts by**) chooses how the remaining accounts are ranked. Pick one of three cards:

- **Expiring tokens first** (recommended). This is the realm default.
- **Most room left first**.
- **Custom**. This opens the sort key builder described under [Sort keys](#sort-keys).

The ties after that are fewest ongoing conversations, then the account name. You cannot change them.

### Sort keys

Use **Custom** to build your own sort keys. Your realm admin decides which sort keys your group may use. Keys you may not use are disabled in the list with "(not allowed)".

| Sort key | What it ranks | Setting |
|---|---|---|
| **Resets first** | The window that limits the account resets soonest. Tokens that would expire get used first. | **Earliest first** or **Latest first** |
| **Most room left** | Spare room for the group after requests in flight. | **Most first** or **Least first** |
| **Plan type** | Plan types, for example unlimited plans before pay-per-token keys. | A ranking of plan types |
| **Provider** | Providers. Unlisted providers go last. | A ranking of providers |
| **Biggest plan** | Tokens per percent: bigger plans first. | **Biggest first** or **Smallest first** |

A custom order has 1 to 5 distinct keys. To rank people, use **1 Try first** instead.

1. Open **My group**, then **Spare order**.
2. Set **1 Try first** and the sort choice in **2**, as described above.
3. For **Custom**, select a key in the list, then **Add**. For a key with a direction, choose the direction. For **Plan type** or **Provider**, use **Add…** to build the ranking. Anything not listed goes last.
4. Use the up and down arrows to move a key. Keys higher in the list win first. A lower key only breaks ties. Use the **x** button to remove a key. At least one key must stay.
5. Check the [preview](#check-the-preview).
6. Select **Save order**.

The page shows "Not saved yet. The preview already uses it." while you have unsaved changes. Select **Discard** to go back to the saved order. After you save, the next new conversation uses the new order.

!!! warning
    If your realm admin removes a sort key that your saved order uses, saving is refused with "The group's spare order uses \<key\>" until you change the order.

### Check the preview

The **Preview** panel shows who serves the next new conversation, with the order you are editing, right now. It updates before you save.

1. Choose a **Person** from your home members.
2. Choose a **Model**.
3. Read the result. It reads **If \<person\> asks for \<model\>**, then **\<Account\>, owned by \<Name\>, answers.** and gives the reason.
4. Read **Tried first but skipped**, which lists the people's accounts that were skipped and why.
5. Read **Then, if it is full**, which shows the account KeyConnect tries next.
6. Read the ranked list of accounts below it. Each column shows the value of one sort key for that account.
7. Open "accounts can't be used for this request" to see why an account was left out.

If the person's own account or a gift serves the request first, the preview says so instead of listing spare accounts.

### Reset to default

1. Select **Reset to default**.
2. Check the order and the preview.
3. Select **Save order**.

Reset loads the realm default order into the editor. It takes effect when you save.

### If someone else saved first

A realm admin or another group admin can save your group's settings while you edit. If they saved first, your save is refused with "Changed by someone else, reload". Reload the page, check the new settings, and make your change again.

### Example

Your group has three people:

- Johnny has a Claude Max account and shares up to 70% of it. It resets in 2 days 4 hours and has 50% room left.
- Derek has a Claude Pro account. It resets in 6 hours and has 25% room left.
- Bob has run out of his own accounts and gifts.

With the default order, Bob's next conversation uses Derek's account. **Resets first** ranks it first, because tokens that reset soon are used before they expire. This is the case in the screenshot above.

To prefer the account with the most room, you move **Most room left** above **Resets first**. The preview for Bob now picks Johnny's account. Select **Save order** to keep it.

## Default limit for new accounts

The default limit is the starting value of "Don't let others go over \<limit\>" on new accounts in your group. Account owners can change theirs.

1. Open **My group**, then **Sharing**.
2. Under **Group rules**, find **Default limit for new accounts**.
3. Choose a value.

The list offers values from 10% up to your group's highest limit, in steps of 5%. KeyConnect applies the value at once to new accounts. It does not change existing accounts.

## Sharing

The **Sharing** page shows what owners share in your group. Owners decide their own accounts in the desktop app. You cannot edit anything here except the default limit.

![The Sharing page: group rules with locked bounds, and the accounts table](../assets/screens/group-sharing.png){ loading=lazy }

*The Sharing page. The bounds are read-only; your realm admin sets them.*

Your realm admin sets these bounds. You can see them but not change them:

| Bound | What it limits |
|---|---|
| **Highest limit** | The most an owner can let others use of an account. |
| **Highest for Claude** | A lower highest limit for Claude accounts. Shows "same" when the group has none. |
| **Biggest gift** | The largest share an owner can give in one gift. |
| **Leftover margin** | Safety added to the owner's pace before leftovers are given away. |
| **Ask expiry** | How many days an ask stays open. |
| **Sort keys you may use** | The sort keys available for your spare order. |

Below the rules, read-only tables list:

- **Accounts**: name, plan, owner, status, the limit where others stop, and each window's use and reset. Credentials and provider emails are never shown.
- **Gifts**: who gives whom how much, for example "Ben → Priya · 20% every week", and how much is used.
- **Asks**: who asked whom, and the status.

!!! note
    You cannot change or stop a gift or an ask.

## Audit

Open **My group**, then **Audit** to read your group's audit log. It is read-only.

![The Audit page: a table of events with time, person, action and change](../assets/screens/group-audit.png){ loading=lazy }

*The Audit page lists events in your group only.*

The log shows events about your group, its members and its accounts: members, invites, rules, gifts, asks and account pauses. Each row shows when it happened, who did it, what it was, and the change. You do not see events of other groups.

You can filter the log by actor, action and time.

Every change you make as group admin is recorded here with you as the actor.

## Rate limits

KeyConnect limits how many changes each group admin can make:

| Action | Limit |
|---|---|
| Add new users or send invites | 20 per hour |
| All other writes, including group account changes and sign-ins | 60 per hour |

Over the limit, the request is refused with HTTP 429 and a `Retry-After` header, and nothing changes. Wait and try again.

You can have at most 3 provider sign-ins in progress at once. Finish or cancel one before you start another.

## Related

- [For members](../members/index.md)
- [Sharing for members](../members/sharing.md)
- [The admin plugin](../admins/plugin.md)
