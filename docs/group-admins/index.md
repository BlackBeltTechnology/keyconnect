# For group admins

As a group admin, you invite people to your group, keep your group's own accounts connected, set whose shared tokens are used first, and follow your group's sharing and activity.

You are a group admin of your home group. A realm admin appoints you on the Groups page. It applies to your home group only.

## What a group admin can and cannot do

| Can | Cannot |
|---|---|
| Invite a new person, or someone from another group | Change anyone's home group |
| Make and revoke invite links | Remove a member whose home group is yours |
| Remove a member from another group who can ask in yours | Manage any other group |
| Set your group's spare order | Change the other sharing limits |
| Set the default limit for new accounts, within your realm admin's limits | See credentials, provider emails or request content |
| Connect and manage your group's accounts | Change or stop a gift or an ask |
| Read your group's accounts, gifts, asks and activity | Share an account with all groups |

If you hold the role but do not have exactly one home group, every group admin page answers "Your account needs exactly one group". Ask a realm admin to fix your groups.

## Find your group pages

1. Sign in to the web workspace.
2. In the sidebar, find **My group · \<group\>**, for example **My group · platform**.
3. It has three pages: **Members**, **Accounts** and **Sharing rules**.

The group's **Activity** page opens from the **Activity** button on **Members**.

Members without the role do not see the **My group** section.

## Members

Open **My group**, then **Members**. The page lists the people of your group and your invite links.

The member table shows **Name**, **Role**, **Last active** and **Action**:

- The **Role** column shows a badge for a **Group admin** or a **Realm admin**.
- A person from another group shows "Can ask for tokens · member of \<group\>". They can ask your members for tokens, and your members can ask them. Their keys and accounts stay in their own group.
- An email marked **(not confirmed)** was typed at sign-up. Nobody checked it.

Click a column heading to sort. Use the funnel beside it to filter.

![The Members page: the member list and the invite links](../assets/screens/group-members.png){ loading=lazy }

*The Members page.*

### Invite a person

KeyConnect asks for no email address and sends no mail. You get a link and pass it on yourself.

1. Select **Invite person**.
2. Copy the link.
3. Send it privately. Whoever opens it first can join.

The link works once. It expires after 7 days, or sooner if your realm admin set a shorter limit. It is shown only once.

The same link works for two kinds of people:

- Someone new selects **Create account**, signs up, and joins your group. The **Desktop app** page opens as the next step.
- Someone who already has an account selects **I already have an account**, signs in, and selects **Join \<group\>**. If they have a home group, they keep it and can ask for tokens in yours.

### Make a team link

Use a team link when several people should join.

1. Select **Team link**.
2. Choose **Expires after**. The longest is your realm admin's maximum.
3. Choose **How many people can use it**: **5**, **10**, **25** or **No limit**.
4. Select **Create link**.
5. Copy the link and send it. It is shown only once.

### Follow your links

The **Invite links** table shows **For**, **Status**, **Expires** and **Used by**. **Used by** names who used a one-person link, or counts the people who used a team link.

A link adds people as members only. It never gives anyone a role. A link that expired, was revoked or is used up shows "This invite link is invalid or has expired".

To stop a link, select **Revoke**. A realm admin can also revoke it on the plugin's **Groups** page.

### Remove a member from another group

1. Find the person in the member table.
2. Select **Remove**.
3. Confirm with **Remove from \<group\>**.

The person stays in their home group. Gifts and asks between them and your group's members end now.

Only a realm admin can remove a person whose home group is yours.

## Accounts

The **Accounts** page shows whose tokens your group can use and who gives what to whom.

### Group accounts

A group account belongs to your group, not to one person. Use it for a team key or a team subscription that everyone
in your group may use. KeyConnect uses it only through your group's spare tokens, after people's own accounts and
gifts, and up to the limit you set (100% by default).

Open **My group**, then **Accounts**. The **Group accounts** table lists each group account with its provider and plan, its status,
**Others stop at** (the limit), and **Managed by** (the admin who connected it). An account that needs a new sign-in
is listed first.

![The Group accounts page: Team Claude needs a new sign-in and shows Sign in again; two API keys below it](../assets/screens/group-accounts.png){ loading=lazy }

*The group accounts. "Sign in again" appears only on the account that needs it.*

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
    - **Through the KeyConnect app** (Claude, Gemini): select **Continue with \<provider\>**. The app names the
      provider, the account and the server. Select **Continue** there and sign in at the provider. The dialog on the
      page finishes by itself. The app must be signed in to the same server as you.
    - **Without the app** (Claude, Gemini): select **Paste the address instead**, then **Open \<provider\>**. After you
      sign in, the browser shows an address that does not load. Copy it from the address bar, paste it into **Address
      of the last page**, and select **Connect**.
5. The dialog reads "\<name\> is connected".

The sign-in page always opens in a new tab and is always an `https://` address. If the provider sends anything else,
the dialog says "The provider sent no safe sign-in page" and nothing opens.

You can also connect group accounts in the desktop app, which signs in with its usual browser login.

### Sign in again

When a group account needs a new sign-in, every group admin of your group gets "\<name\> needs to sign in again" in
the web workspace and the desktop app. The group's other accounts keep working meanwhile.

1. Open **My group > Accounts**.
2. Select **Sign in again** on that account's row.
3. Sign in to the provider as in [Connect a subscription login](#connect-a-subscription-login), step 4.

The first admin who finishes fixes it for everyone. The status returns to **Active**.

### Change a group account

Each change saves on its own and is written to the audit log with you as the actor.

| To | Do this |
|---|---|
| Change the limit | Choose a value in **Others stop at**, from 10% to 100%. |
| Stop it for a while | Select **Pause**. New requests stop using it at once. Select **Resume** to use it again. |
| Rename it | Open the row's **⋯** menu, select **Rename**, enter the new name, then **Save name**. |
| Remove it | Open the row's **⋯** menu, select **Disconnect** and confirm. Your group's spare tokens stop using it now, and conversations on it move to another account. |

If a realm admin paused the account in the plugin, **Resume** answers "A realm admin paused this account." Ask a
realm admin. Realm admins see your group accounts in the plugin as "Group account · \<group\> · managed by \<name\>"
and can pause, resume or disconnect them there; connecting one stays with you, on this page.

Members cannot change group accounts.

## Sharing rules

Open **My group**, then **Sharing rules**. The page has your spare order, the **Who answers** list and your group's limits.

### Spare order

The spare order decides which shared account KeyConnect uses first when someone in your group has run out of their own accounts and gifts. It only ranks accounts that still have room for that person. It never lets anyone go past an owner's limit.

To serve a new conversation, KeyConnect tries these sources in turn:

1. The person's own accounts.
2. Gifts they received.
3. Your group's spare tokens, in the order you set here.

![The spare order: two sort keys on the left, the preview on the right](../assets/screens/group-order.png){ loading=lazy }

*The spare order with its preview.*

#### The default order

Until you save an order, your group uses the realm default:

1. **Resets first**, earliest first.
2. **Most room left**, most first.

Two tie-breakers always follow your order and you cannot change them: fewest ongoing conversations, then the account name. The page shows them as "Ties after that: fewest ongoing conversations, then the account name."

#### Build an order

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

#### Sort keys

Use **Custom** to build your own sort keys. Your realm admin decides which sort keys your group may use. Keys you may not use are disabled in the list with "(not allowed)".

| Sort key | What it ranks | Setting |
|---|---|---|
| **Resets first** | The window that limits the account resets soonest. Tokens that would expire get used first. | **Earliest first** or **Latest first** |
| **Most room left** | Spare room for the group after requests in flight. | **Most first** or **Least first** |
| **Plan type** | Plan types, for example unlimited plans before pay-per-token keys. | A ranking of plan types |
| **Provider** | Providers. Unlisted providers go last. | A ranking of providers |
| **Biggest plan** | Tokens per percent: bigger plans first. | **Biggest first** or **Smallest first** |

A custom order has 1 to 5 distinct keys. To rank people, use **1 Try first** instead.

1. Open **My group**, then **Sharing rules**.
2. Set **1 Try first** and the sort choice in **2**, as described above.
3. For **Custom**, select a key in the list, then **Add**. For a key with a direction, choose the direction. For **Plan type** or **Provider**, use **Add…** to build the ranking. Anything not listed goes last.
4. Use the up and down arrows to move a key. Keys higher in the list win first. A lower key only breaks ties. Use the **x** button to remove a key. At least one key must stay.
5. Check the [**Who answers** list](#who-answers).
6. Select **Save order**.

The page shows "Not saved yet. The preview already uses it." while you have unsaved changes. Select **Discard** to go back to the saved order. After you save, the next new conversation uses the new order.

!!! warning
    If your realm admin removes a sort key that your saved order uses, saving is refused with "The group's spare order uses \<key\>" until you change the order.

#### Who answers

The **Who answers** list shows who would serve the next new conversation, with the order you are editing. It changes as you edit, before you save. Nothing is sent.

1. Choose a **Person**.
2. Choose a **Model**.
3. Read the numbered list. The first account has the badge **Answers**.

Each row names the owner and what your order compares, for example the time to reset and the percent left. Accounts that cannot answer come last, with the reason. In **Try first**, a person who shares no account is marked "Shares no account, so this changes nothing".

#### Reset to default

1. Select **Reset to default**.
2. Check the order and the **Who answers** list.
3. Select **Save order**.

Reset loads the realm default order into the editor. It takes effect when you save.

#### If someone else saved first

A realm admin or another group admin can save your group's settings while you edit. If they saved first, your save is refused with "Changed by someone else, reload". Reload the page, check the new settings, and make your change again.

#### Example

Your group has three people:

- Johnny has a Claude Max account and shares up to 70% of it. It resets in 2 days 4 hours and has 50% room left.
- Derek has a Claude Pro account. It resets in 6 hours and has 25% room left.
- Bob has run out of his own accounts and gifts.

With the default order, Bob's next conversation uses Derek's account. **Resets first** ranks it first, because tokens that reset soon are used before they expire.

To prefer the account with the most room, you move **Most room left** above **Resets first**. **Who answers** for Bob now puts Johnny's account first. Select **Save order** to keep it.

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

### Limits

You set one limit. Your realm admin sets the others, and you can only read them.

The default limit is the starting value of "Don't let others go over \<limit\>" on new accounts in your group. Account owners can change theirs.

1. Open **My group**, then **Sharing rules**.
2. Under **Limits**, find **Default limit for new accounts**.
3. Choose a value.

The list goes from 10% up to your group's highest limit, in steps of 5%. The new value applies to new accounts only.

| Read-only limit | What it limits |
|---|---|
| **Highest limit** | The most an owner can let others use of an account. |
| **Highest for \<provider\>** | A lower highest limit for one provider, when there is one. |
| **Biggest gift** | The largest share an owner can give in one gift. |
| **Leftover margin** | Safety added to the owner's pace before leftovers are given away. |
| **Ask expiry** | How many days an ask stays open. |

The page also lists the sort keys you may use.

![The group's limits](../assets/screens/group-sharing.png){ loading=lazy }

*Limits your realm admin sets are read-only.*

## Members' accounts, gifts and asks

These are on **My group > Accounts**, below the group accounts. They are read-only.

- **Members' accounts**: each owner decides in the desktop app how much others can use. Credentials and provider emails are never shown.
- **Gifts**: who gives whom how much, and how much is used.
- **Asks**: who asked whom, and the status.

You cannot change or stop a gift or an ask.

## Activity

Open **My group**, then **Members**, then select **Activity**. It lists every change in your group, newest first: when, who and what. It is read-only.

![The group's activity list](../assets/screens/group-audit.png){ loading=lazy }

*Activity shows your group only.*

Click a column heading to sort, or use its funnel to filter. Every change you make as group admin is recorded with you as the actor.

## Rate limits

KeyConnect limits how many changes each group admin can make:

| Action | Limit |
|---|---|
| New invite links | 20 per hour |
| All other writes, including group account changes and sign-ins | 60 per hour |

Over the limit, the request is refused with HTTP 429 and a `Retry-After` header, and nothing changes. Wait and try again.

You can have at most 3 provider sign-ins in progress at once. Finish or cancel one before you start another.

## Related

- [For members](../members/index.md)
- [Sharing for members](../members/sharing.md)
- [The admin plugin](../admins/plugin.md)
