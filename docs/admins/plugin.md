# The KeyConnect plugin

The **KeyConnect** workspace in the LiteLLM admin site is where realm admins see and change everything KeyConnect
owns. Its menu is one short list: [Groups](#groups), [People](#people), [Accounts](#accounts), [Models](#models),
[Health](#health), [Audit log](#audit-log) and [Usage](#usage). API keys are on **People**. Moved and refused requests
are on **Health**.

!!! note "LiteLLM's own pages"
    The plugin is where you change KeyConnect data. LiteLLM's own Virtual Keys, Teams, Internal Users, Models, Access
    Groups and Budgets pages stay visible, but saving there is refused. See [LiteLLM and KeyConnect](litellm.md).

On a phone or in a narrow window the sidebar is behind the menu button at the top left.

**Usage** is a link in the sidebar. It opens the web client's metrics in a new tab (see [Usage](#usage)).

Your name and role appear at the foot of the plugin's sidebar once LiteLLM's sign-in has been checked.

Every change you make in the plugin is written to the [audit log](#audit-log) with your name and the source "LiteLLM
plugin". Writes are limited to 60 per admin per minute.

The realm admin does not edit the order in which shared accounts are tried. Each group admin sets that in the web
client, under **My group > Sharing rules**. The Groups page shows the current order and can reset it to the default.
See [For group admins](../group-admins/index.md#spare-order).

---

## Setup

### Groups

Who is in each group, and how much they can share. Pick a group from the tabs at the top. The page has three cards:
**Members**, **Sharing limits** and **Invite links**.

**New group.** Creates a group with no members. Its name must be unique: a second group named the same is refused
with "A group named <name> already exists". LiteLLM gets a team for it within 10 seconds.

**Rename.** Keeps the members, accounts, keys, gifts, queue, usage history and the LiteLLM team. Only the name changes.

**Delete.** Opens a confirmation that lists the group's members and accounts. Members lose this group as their home or
ask-only group, and their keys and accounts are moved or paused as the confirmation says. Nothing changes until you
confirm.

![Groups](../assets/screens/plugin-groups.png){ loading=lazy }

**Members.** Lists the group's people, including people from other groups who can only ask for tokens here (marked
**Guest**). Choose **Member** or **Group admin** on a person's row. Only people whose home group is this group can be
its group admin. To move people, use the **People** page.

**Sharing limits.** The outer limits. Owners and group admins can only choose values inside them. Two are shown:

| Setting | Meaning |
|---|---|
| **Share of one account** | The most any owner can let others use of an account. |
| **One gift** | The largest gift one person can give another. |

Select **More rules** for the others:

| Setting | Meaning |
|---|---|
| **Share of a Claude account** | The same as the first limit, for Claude accounts only. |
| **Reserve when sharing leftovers** | Safety added to the owner's pace before leftovers are given away. |
| **Unanswered asks end after** | Days before an unanswered ask lapses. |
| **Members may use shared tokens before their own** | On by default. Turning it off asks you to confirm, then puts the group's spare tokens back at the end of every member's queue. |

**More rules** also opens by itself when a rule in it stops you from saving.

**Whose tokens are used first.** Under **More rules**, the page states the group's current order as one sentence. It
does not show an order editor: the group admin sets the order. You can:

- Tick the sorting options under **Sorting the group admin may use**: **Resets first**, **Most room left**,
  **Plan type**, **Provider**, **Biggest plan** and **Try first**. An unticked option is locked for the group.
- Select **Reset the group's order to the default**.

If the group's order uses an option, you cannot untick it. Reset the order first.

**Invite links.** The links that group admins made for this group. Select **Revoke** to end a link at once. The revoke
is audited. **A link works for** (1, 7, 14 or 30 days; 7 by default) holds for every group and for both admin types. It
saves as soon as you pick it, and links made earlier keep their expiry.

**To save:** after any change, a bar appears at the bottom with **Discard** and **Save**. If another admin saved first, your
save is refused and **Reload** shows the new values.

!!! warning "Lowering a bound"
    If a lower bound would cut someone's existing limit or gift, KeyConnect lists every change it will make in a dialog.
    Select **Save and clamp** to apply them. The people affected are notified, and every clamp is audited.

### Models

The models people can call, in one section per maker (Anthropic, OpenAI, Google and so on). Each section header shows
how many models it holds, the groups that can use them and the routes that serve them. A group can use a model when one
of its active accounts serves it. Connect or pause accounts to change that.

![Models](../assets/screens/plugin-models.png){ loading=lazy }

A row shows the model, its short names, context size, maximum output, price per 1M tokens (in / out) and groups. Under
the title, one line says where the price and limit data came from, when it was last updated and how many models it lists.

**Many models.** With more than 30 models every section starts closed. Use **Search** (model id or short name), the
**Provider** and **Group** filters, or **Expand all**. A search or filter opens the sections with matches and hides the
others, and the count reads "Showing N of M models". A dated version such as `claude-haiku-4-5-20251001` folds under
its alias as "1 dated version".

**Short names** are alternative names for a model, for example `opus`. To add one:

1. Select **Add short name** (or open a model and select it there, with the model already chosen).
2. Enter the short name and choose the model it points to.
3. Select **Add**.

The **Short names** tab lists them all; select **Remove** to delete one. A short name can only point to a model of the
same provider, and a word that is already a short name or a model name is refused.

#### Model drawer

Select a model to see its short names, context size, maximum output, price per 1M tokens (input, output and cache
read), what it can do (vision, tools, reasoning, prompt caching, PDF input), its dated versions, and the routes that
serve it with their account count, groups and address. It shows no key, owner email or internal id.

#### Connection settings

In the drawer, **Change for this model** sets two timeouts:

- **Whole answer**: 30 to 600 seconds.
- **First byte**: 10 to 600 seconds, at most the whole-answer timeout. It also limits the gap between two parts of a
  streamed answer.

If another admin changed the same settings meanwhile, your save is refused and **Reload** shows theirs.

Leave a field empty to use the route's value, then the gateway default (600 s and 120 s). The drawer shows where each
value comes from. A model's dated versions use its values. A request's own timeout is ignored: only these settings
count. Select **Route settings** on a route to set the same timeouts for every model served through it, and, on a route
that uses an API key, up to 10 extra headers. A model's value wins over its route's.

Extra header values are write-only. They are stored encrypted and never shown again: the drawer lists the name with
"Set, hidden", **Replace** and **Remove**, and the audit log lists names only. KeyConnect refuses names that carry
credentials (`Authorization`, `X-Api-Key`, cookies), transport headers, and headers KeyConnect or LiteLLM sets itself
(`Anthropic-Beta`, `User-Agent`, `X-LiteLLM-*`). Subscription sign-ins (Claude, ChatGPT and the like) send only what the
provider's own app sends, so their route has no header field.

Saved route settings are written into each of the route's accounts in LiteLLM. If someone changes them on LiteLLM's own
page, KeyConnect puts them back and records it in the audit log.

**Set by KeyConnect, not editable here:** keys and endpoint, retries, message and thinking handling, rate limits and
order, and prices. Each has one sentence in the drawer saying why. Every change on this page is audited.

---

## People and access

### People

Everyone in KeyConnect, with their home group and any groups they can ask in. Sort by a column heading, or filter with its funnel.

**Add people** has two ways:

- **One person.** Enter their name, email and home group (and tick **Group admin** if they run it). KeyConnect shows a
  temporary password once: send it with the email. They sign in at once and choose their own password the first time.
- **Invite link.** Pick the group, how long it lasts and how many people can use it. Share the link (shown once); each
  person makes their own account and joins that group.

If someone loses a device with their passkey, open them and select **Remove passkeys**. It also signs them out everywhere. They then sign in with their password.

If someone loses their password, open them and select **Set a temporary password**. After the first sign-in, names,
emails and passwords are the person's own, in Keycloak's account pages.

A realm admin has neither button. Temporary passwords are guarded: you cannot set one for another realm admin (the server operator uses
[`jobs admin-password`](../get-started/first-admin.md#lost-password-or-second-check) for that), nor add
someone whose email already has an account (send them an invite link instead). Both need a sign-in from the last 15
minutes: if yours is older, the dialog offers **Sign in again**. When mail is set up, the person also gets a security
notice that an admin set a new password.

An email marked **(not confirmed)** was typed at sign-up. Nobody checked it.

![People](../assets/screens/plugin-people.png){ loading=lazy }

Select a name to open a drawer. It has these controls:

- **Home group** selects the one group the person belongs to. Changing it asks for confirmation and lists the effects
  (for example "Her 2 gifts end, her keys and her Claude Max move to data"). Nothing changes before you confirm.
- **Can also ask in** and **Roles** are the same kind of row: one tag per value. Select **-** on a tag ("Remove <value>") to
  take it away, or **Add group** / **Add role** to pick from the values still available (arrow keys move in the menu,
  Escape closes it). A **Realm admin** shows only that tag, since it covers **Group admin of <home group>**; removing
  it leaves "Member". The last realm admin cannot be removed: the drawer says "Appoint another realm admin first.".
- **Suspend access** blocks the person's keys within 60 seconds, pauses their own accounts, ends their gifts and asks,
  and signs them out. The drawer then shows "Suspended" with **Restore**. Restoring unblocks keys and resumes accounts;
  ended gifts and asks stay ended. A suspended person who signs in sees "Your access is suspended".

The drawer also shows the person's keys, accounts and gifts, and two buttons that act on everything they own:

- **Revoke all keys (n)** stops every key of that person, on every server. Use it for a stolen laptop.
- **Pause all accounts (n)** stops routing to every account that person owns.

Each action asks you to confirm. Changes with effects list those effects first. The person is notified and every
change is audited.

![A person drawer with Revoke all keys and Pause all accounts](../assets/screens/plugin-person.png){ loading=lazy }

### API keys { #api-keys }

The **API keys** list is on the **People** page. It shows every API key people use. People create their own keys in the web workspace; here you can only revoke one. Secrets
are never shown.

![Keys](../assets/screens/plugin-keys.png){ loading=lazy }

**To revoke a key** (for example, for a lost laptop):

1. Filter by person, key name or group (the funnel on a column).
2. Select **Revoke** and confirm.

The key stops working at once on every server, the owner is notified, and the revoke is audited. It cannot be
restored; the owner creates a new key. To revoke all keys of one person, use the **Revoke all keys** button in
[People](#people).

!!! info "Suspended keys"
    "Suspended" is automatic: a person's keys are suspended while they belong to more than one group, and work again
    once that is fixed. You cannot suspend a key by hand.

---

## Operations

<span id="accounts-and-providers"></span>

### Accounts { #accounts }

Every connected account, in every group, grouped by provider (Claude, ChatGPT, DeepSeek and so on). Each provider
shows its account count, and when open its error rate and slow requests in the last hour.
Credentials and provider emails are never shown.

Each provider starts collapsed, showing only that summary line and its **Pause** button. A provider with an account that
needs attention (paused, or failing to refresh its sign-in) says so on that line, for example "1 needs attention". Click a
provider's name to open it, or use **Expand all** and **Collapse all**.

![Accounts](../assets/screens/plugin-pool.png){ loading=lazy }

Each account shows its owner and group, its status, and for a group account "Group account · \<group\> · managed by
\<name\>" instead of an owner. Only a provider shared with all groups says **Shared with all groups**. The last column depends on the
kind of account:

- **Subscription accounts** show the limit that runs out first, for example "5-hour window 62% used".
- **API keys** show the price per 1M tokens and the spend this week, for example "$0.27 / $1.10 per 1M tokens, $14 this
  week".

Filter by **Group**, **Provider** and **Status**. Select an account to see every limit window.

![Account details](../assets/screens/plugin-pool-details.png){ loading=lazy }

**To pause an account for everyone:**

1. Select the account.
2. Select **Pause for everyone** and confirm.

KeyConnect stops routing to it at once, including for its owner, who sees "Paused by an admin". Active gifts on it
are skipped, not ended. Select **Resume** to undo.

**To pause a provider for everyone** (for example during an outage), select **Pause** next to the provider, then
confirm. No new request goes to any account of that provider. Its owners see "Paused". Conversations already running on
it move to other accounts and keep their thinking signatures. Select **Resume** to undo.

**Shared accounts.** Select **Add shared provider** to share an account with all groups. A search lists every
provider. Pick one from:

- **Sign in with an account**: Claude, ChatGPT, GitHub Copilot, Gemini or Kimi.
- **Use an API key**: the common ones, or **Show all** for the rest. Pick **Other (OpenAI-compatible)** for any
  other. Heroku asks for its API base.

Some LiteLLM providers are not offered, because no request to them can succeed through LiteLLM: fal.ai, GDC, Microsoft
365 Copilot, Predibase, SageMaker, SageMaker Nova, Vertex AI (beta) and vLLM. The hosted vLLM entry stays. GradientAI is
offered.

For a personal plan, a warning asks you to check the provider's terms first: it may block a plan that a whole company
uses. Your confirmation is recorded in the audit log.

**To share an API key:**

1. Select **Add shared provider**, then **Use an API key**.
2. Enter a **Name** (optional). Left empty it is called, for example, "DeepSeek (shared)".
3. Enter the provider's fields. Select **More fields** for the rare ones.
4. Enter the **Weekly budget in dollars**.
5. Choose **Each group may use**: an even share, **Up to half each** or **No cap**.
6. Select **Check and add**.

KeyConnect checks the key with one call, stores it encrypted and shows only its last 4 characters afterwards.
If you enter your own **API Base**, it must be the address in front of `/models`, for example `https://llm.example.com/v1`.
KeyConnect refuses an address where nobody answers.

For your own server, also enter the **Input price** and **Output price** in dollars per 1 million tokens, or 0 if it costs
nothing. KeyConnect counts the weekly budget with them, for every model on that server. To change a price, disconnect the
account and add it again. An account added before KeyConnect asked for prices is counted at the highest price in the model
catalog, which uses up a budget quickly: add it again too.

**To share a sign-in:**

- Claude and Gemini: select **Continue with \<provider\>**. The KeyConnect app on this computer opens and names the
  provider, the account and the server. Select **Continue** there and sign in at the provider. The window on the page
  then closes by itself. The app must be signed in to the same server as the same person.
- Without the app: select **Paste the address instead**, open the provider, sign in, then paste the address of the last
  page. That page does not load, which is expected.
- ChatGPT, GitHub Copilot and Kimi: enter the code. The window continues by itself.

KeyConnect does not use a shared plan while it cannot read how much of it is used. It tries a shared sign-in before a
shared API key. Both come after the person's own accounts and the group's spare tokens.

**To set each group's cap:** open the shared account and find **Each group's cap this week**. Set a whole percent for
each group, then **Save**, or **Discard**. **Reset to even split** sets every group to an equal share. For an API key,
the percent is of the weekly budget. For a sign-in, the percent applies to every limit window (5-hour and weekly). A cap
cannot go below what the group already used.

A group at its cap is refused with a retry time. The other groups are still served.

When a provider ends a shared sign-in, KeyConnect shows a notification on every plugin page and a red number at
**Accounts**. The row says **Signed out**. Every realm admin gets one email listing all signed-out shared accounts, and
the operator alert webhook gets one message. Any realm admin can select **Sign in again**. The name and caps stay.
The notification leaves after 10 seconds. The number and the row stay until someone signs in again.

To remove a shared account, open it, select **Disconnect** and confirm. No group can use it any more, and KeyConnect
deletes its key or sign-in. Past usage stays. To use it again, add it again and set its caps. To stop it only for a while, select **Pause for everyone** instead. Only realm admins pause, change or disconnect it. Group
admins and members see "Only a realm admin can change a provider shared with all groups."

**Group accounts** belong to a group, not a person. Group admins connect them for their own group in the web
workspace (**My group > Accounts**, see [For group admins](../group-admins/index.md#group-accounts)); every
group admin of that group gets their sign-in reminders. Here they show as "Group account · \<group\> · managed by
\<name\>". Select one to pause it for everyone (its group admins can't resume it until you do), to resume it, or to
**Disconnect** it after confirming: the group's spare tokens stop using it at once and its sign-in or key is deleted.
This page has no button to add a group account; a group admin connects it again in the web workspace.

**Gifts** are listed below the accounts: a share of someone's account given to one person, renewed every period.
**Used** shows how much has gone. To end a gift given by mistake, select **End gift** and confirm. Both people are
notified.

### Health

Is everything up, and were requests moved or refused? Check here first when people report errors.

![Health](../assets/screens/plugin-health.png){ loading=lazy }

The page is one list of checks: LiteLLM, keyconnect-api, Keycloak, Postgres, Redis, the membership sync, the last
reconcile, running versions, router settings and edits refused on LiteLLM's own pages. Each row says **Healthy** or
**Issue**, with a one-line reason.

- Checks with an issue are listed first and open. Select a row to see its diagnostics.
- Diagnostics show a status code (for example `unreachable` or `timeout`), latency, the last success and a correlation
  id. Raw error text and connection details are never shown here; they go to the server log.
- **Router settings** come from the server configuration. The page shows them read-only; change them in git.
- **Edits refused on LiteLLM's pages** lists every save refused on LiteLLM's pages, with the admin's name, the request
  and the LiteLLM page.

Checks run every 30 seconds. **Refresh failing** on an account means its sign-in expired: its owner must reconnect it
in the desktop app.

### Requests in the last 7 days { #requests }

This list is on the **Health** page. It shows every request in the last 7 days that moved to another account or was refused. Counts show requests **moved**,
**refused** and **lost**. A lost request must always be 0.

![Requests page](../assets/screens/plugin-requests.png){ loading=lazy }

Click a column heading to sort, or use its funnel to filter.

| Column | Meaning |
|---|---|
| **When** | When the request happened. |
| **Person** | Who made the request. |
| **What happened** | For example "Refused: every Claude account at its limit for others". |
| **Result** | **Moved** (answered by another account) or **Refused**. For a refusal, the page shows when the person can retry. |

### Audit log

Every change and every refused attempt, newest first: keys, gifts, rules, memberships, group admin appointments,
invite links, and corrections KeyConnect made on its own. Rows are kept for a year and cannot be edited.

![Audit log](../assets/screens/plugin-audit.png){ loading=lazy }

Each row shows when, who and through which surface ("via LiteLLM plugin", "via web", "via desktop"), what changed, and
the old and new values. A refused attempt shows a **Refused** badge. For example, a group admin who tries to revoke an
invite link of another group is logged as refused. "reconcile" and "sync" are KeyConnect putting things back or applying
rules.

Filter by **Group**, **Source**, **Outcome** (**Done** or **Refused**) and **Time**, or search for a person, account or
action.

---

## Usage

**Usage** in the sidebar opens the web client's metrics with scope **All groups** in a new tab, signed in with the same
Keycloak session. The figures live there, so this plugin does not duplicate them.

## Related

- [For admins](index.md)
- [LiteLLM and KeyConnect](litellm.md)
- [For group admins](../group-admins/index.md)
- [Deploy and operate](../deploy.md)
