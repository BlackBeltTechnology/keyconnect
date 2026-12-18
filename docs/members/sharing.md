# Share and ask for quota

You decide how much of each of your accounts others may use, and you can ask teammates for tokens when you run low.

You do all sharing actions in the desktop app. The web workspace only shows the number of open asks, with "Answer in the desktop app".

## How routing works for you

Each person has one ordered queue. KeyConnect serves a new conversation from the first item in your queue that has the model and has room for you:

1. Your own accounts.
2. Gifts you receive, in the order they were approved.
3. The group's spare tokens. This item is last unless you move it (see [Your queue](#your-queue)).
4. Providers shared with all groups, if your realm admin added one. They always come after your whole queue, and your
   group can use each of them up to its weekly cap.

You always get your own accounts first. You are never stopped on an account you own.

When no item has room, the request fails with HTTP 429 `keyconnect_no_room`. When your group reached its cap on a
shared provider, the 429 carries `Retry-After` with the time the group's oldest spend of the week drops out.

### The group's spare tokens

The group's spare tokens are the accounts that other members share with the group, plus the group's own group accounts (a team key or subscription that a group admin connected for everyone in the group). Each person gets an equal split of what is available. Within the spare tokens, KeyConnect picks the account to use by the group's spare order.

The default spare order is: the account whose window resets first, then the account with the most room left.

!!! note "New in this release"
    The spare order is a group setting that a group admin can change. A group admin can also choose other keys, such as plan type or provider. See [For group admins](../group-admins/index.md).

The spare order only ranks accounts you may already use. It never gives you access to more.

## Share one of your accounts

1. Open the **Accounts** tab and expand the account.
2. Turn on **Let my group use it**.
3. Move the **Don't let others go over** slider. It moves in 5% steps.
4. Optional: turn on **Give away what I won't use**.

There is no Save button. Each switch saves when you flip it and the slider when you let go. A quiet "Saved" shows next to the control. If a change cannot be saved, the control goes back to its stored value and the reason shows next to it. A saved change applies to the next request.

A new account starts with sharing off.

### The limit

The slider sets the share of the account that others may use. While you move it, a sentence under the slider says what it means:

> Others can use your tokens until 70% are used. You are never stopped.

With **Give away what I won't use** on, it adds: "Near the reset, others may also use what you likely won't."

The lowest limit you can pick is the larger of 10% and the total of your active gifts, rounded up to a multiple of 5. The highest limit is set by your admin. The default is 80%.

### Give away what I won't use

When this is on, others may also use tokens you are unlikely to need before the window resets. KeyConnect estimates this from your own pace. With no history yet, nothing is given away.

### Other plan types

| Plan type | What you can set |
|---|---|
| Subscription plans with percent windows | Limit, gifts, **Give away what I won't use** |
| Dollar plans (API keys with a weekly budget) | A limit shown in dollars per week. No **Give away what I won't use**. |
| Rate-limited and unlimited plans | Only **Let my group use it**. No slider and no gifts. |

### Turn sharing off

Turn off **Let my group use it**. It saves at once. People with an active gift still use it.

## Worked example

Johnny has a Claude Max account. He turns on **Let my group use it** and sets the limit to 70%.

- Bob has no account and runs out of his own tokens. His requests go to the group's spare tokens. Johnny's account serves Bob until it reaches 70% used.
- Derek shares a Claude Pro account. It resets in 6 hours, and Johnny's resets in 2 days. With the default spare order, KeyConnect uses Derek's account first, because it resets first.
- Johnny is never stopped. He can use his account up to 100%, also above 70%.

## Give tokens to one person

A gift is a share of one account that is reserved for one person. Others cannot use it up.

- A gift is a percent of every window of the account. It renews at each reset.
- The label names the longest window, for example "20% every week".
- On dollar plans a gift is dollars per rolling 7 days, labelled "every week".
- A gift lasts for 1 day, 1 week or until you stop it.
- A gift sits inside your limit.

You create a gift by answering an ask. To stop a gift, expand the account and click **Stop** next to it. The app shows "<name> no longer gets tokens from <account>". The gift ends at once.

## Ask for tokens

1. Open the **Asks** tab.
2. Click **+ Ask**, or click **Ask** next to an account.
3. Pick an account. Search by account, owner or provider.
4. Set the amount. It goes from 5% up to the owner's group's biggest gift, in 5% steps.
5. Under **How long**, choose **1 day**, **1 week** or **Until stopped**.
6. Optional: add a message of up to 200 characters.
7. Click **Send**.

The app shows "Sent. <name> gets a notification." Your ask appears under **You asked** as **Waiting**.

You can ask members of your own group. You cannot ask for unlimited or rate-limited accounts.

The accounts you asked for most recently come first, newest ask first. Accounts you never asked follow, the one with the most room left first. The picker uses the same order.

An account can show a reason instead of **Ask**:

| Label | Meaning |
|---|---|
| Asked for N% | You already have an open ask for it. |
| Signed out | The owner needs to sign in again. |
| Paused by an admin | An admin paused the account. |
| Not available right now | The account's refresh is failing. |
| Not enough room to ask | Less than 5% is left to give. |

You can have 5 open asks at the same time. After a "No thanks", you can ask for the same account again after 24 hours.

### Asks expire

An ask expires if nobody answers it. The default is 7 days, and your group can change it. An expired ask shows "No answer". You can ask again.

An ask also closes if the owner disconnects the account.

## Answer an ask

The **Asks** tab shows **People asking you**. Each card reads "<name> asks: can I get N% of your <account> every <window>?".

1. Move the **Give <name>** slider if you want to give less.
2. Click **Yes, give N%** or **No thanks**.

The app shows "<name> now gets N% of <account> every week" or "Told <name> no, nicely". The asker sees "Said yes" or "Said no". There is no reason field.

The slider ends at the smaller of the group's biggest gift and your limit minus gifts you already gave, rounded down to 5%. When less than 5% is left, **Yes** is disabled and the card shows "Not enough room left to give".

You can also answer from the system notification with **Yes, give N%**, **Open** or **Later**. The server checks the room again.

## Your queue

The queue shows the order in numbered items. The app uses the first item that can serve the model and has room.

- Your own accounts come first. A new account joins right after your last own account.
- A new gift joins just before the group's spare tokens when they are last, else at the end.
- An ended gift leaves by itself. The app shows "<name>'s gift on <account> ended. It left your queue."
- A gift on an account that is not active stays in the queue and is skipped.
- **Group's spare tokens** can move like any other item, for example to use the group's leftovers before your own subscription. When your realm admin turns this off for your group, it is always last and has no move buttons.

To change the order, move an item up or down. Each move is saved at once and applies to the next new conversation. If the queue changed on another device, the app shows "Your queue changed elsewhere. This is the current order."

Open **Group's spare tokens** to see the accounts in it, with the owner and how much is left for your group.

### Running low

When the item before the spare tokens with the most left has 15% or less left, **Accounts** shows "<N>% left this <window>" with **Ask**. You can dismiss it until the window resets. With **Running low** on, you also get one notification per window.

## Ask-only membership in another group

Your admin can make you an ask-only member of another group. Your keys, accounts and queue stay in your home group.

- You can ask members of that group for tokens. Their accounts appear in the ask picker under "<group> · ask only".
- Their members can ask you for your accounts.
- Gifts work as usual.
- Neither group's spare tokens are shared with the other.

!!! note "New in this release"
    A group admin can invite you. A card appears at the top of the web workspace: "<name> invites you to join <group> as an ask-only member. You can ask <group> members for tokens; your keys and accounts stay in <home group>." Click **Join** or **No thanks**. The text of the card and the whole invitation flow are being built.

If you leave an ask-only group, the gifts and asks between you and its members end. Your home group's gifts stay.

## Related

- [For members](index.md)
- [Connect your tools](api-keys.md)
- [Desktop app](desktop-app.md)
- [Signing in with a passkey](../passkeys.md)
- [For group admins](../group-admins/index.md)
