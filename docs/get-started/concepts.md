# Concepts

The handful of ideas you need to understand how KeyConnect decides where a request goes.

## Group

A **group** is a team that shares quota, kept as a KeyConnect group. Every person has exactly one **home group**. A
person can also be an **ask-only** member of other groups: they may ask that group's members for quota, but do not
use its spare tokens.

## Account

An **account** is a subscription (Claude, ChatGPT, GitHub Copilot, Gemini, Kimi) or an API key (Z.ai GLM Coding Plan, Z.ai API,
OpenAI and other providers) that a member connects in
the desktop app. The owner decides how much of it others may use:

- **Don't let others go over** (the limit): others can use the account until its quota window reaches this percentage, for
  example 70%. The owner is never refused.
- **Give away what I won't use** (leftovers): near the reset, quota the owner is not on pace to use becomes
  available to others too.

Each account has one or more **quota windows** (for example a 5-hour and a weekly window). The window that runs out
first is the one that matters.

## API key

Each member creates personal **API keys** in the web workspace and uses them in their tools. A key belongs to a
person, not to an account: KeyConnect picks the account for every request.

## Where a request goes

For every new conversation, KeyConnect tries in this order and stops at the first that has room:

1. **Your own accounts.**
2. **Gifts**: a share of someone else's account reserved for you, for example 20% every week.
3. **Your group's spare tokens**: other members' accounts, up to their limits, ranked by the group's **spare order**.
4. **Providers shared with all groups**: an API key the company pays for, added by a realm admin. Each group may use
   it up to its weekly cap.

The default spare order is **resets first** (use tokens that would expire soonest), **then most room left**, then
fewest pinned conversations.

!!! example "Johnny, Derek and Bob"
    Johnny shares his Claude Max up to 70%. Derek shares his Claude Pro, which resets in 6 hours. Bob has used up
    his own account. Bob's next conversation goes to **Derek's Claude Pro**: both have room, and Derek's resets
    first, so its tokens would otherwise go unused.

A conversation stays on its account (it is **pinned**) so its thinking history is kept. If that account fills up,
the next turn moves to another account and keeps its thinking signatures. If no account has room, the request is
refused with a time to retry: never dropped silently.

## Ask and queue

A member who needs more can **ask** a specific person for tokens. The owner answers in their desktop app; a yes
becomes a gift. Each member's **queue** lists where their requests can go, and they can reorder it.

## The admin side

Admins work in the **LiteLLM admin site**. Its workspace switcher has **AI Gateway** (LiteLLM's own pages) and
**KeyConnect** (the KeyConnect plugin). See [For admins](../admins/index.md).
