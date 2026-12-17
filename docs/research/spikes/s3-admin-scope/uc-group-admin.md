# Group admin: use cases, responsibilities, scope fixes

Status: analyst proposal. Sources: the change `group-admins-and-admin-plugin` (proposal table, group-administration,
admin-plugin and litellm-admin specs) and the mocks `mockups/admin-surfaces/js/group.js` and `js/plugin.js`.

Direction used here: each group decides its own spare order (including who is tried first) and its own default limit.
The realm admin sets the fences (bounds, allowed sort keys), models, groups, provider-wide and router-wide settings.
Group admins also manage users of their own group.

## 1. Use cases for the group admin

The group admin web pages, fewest possible: **Members**, **Spare order**, **Sharing**, **Audit**. Four sidebar items
under "My group". Nothing else.

| ID | Goal | Trigger | Page |
|---|---|---|---|
| UC-G-01 | See who is in my group: home members, ask-only members, pending invites | A person asks "am I in?", or I start my day | Members |
| UC-G-02 | Add a new person to my group | A new colleague starts and has no KeyConnect user | Members, "Add person" |
| UC-G-03 | Invite an existing user as ask-only member, or withdraw the invite | A colleague from another group needs to ask for quota here | Members, "Invitations" |
| UC-G-04 | Remove an ask-only member | The person no longer works with the group | Members |
| UC-G-05 | Decide whose quota is used first (people tried first) | A member's account should carry the group's load, or a member asks to be spared | Spare order, "Try first" |
| UC-G-06 | Choose how the other accounts are sorted (expiring first, most room first, custom) | The group notices wasted tokens or drained accounts | Spare order, "Sort the accounts by" |
| UC-G-07 | Check a change before saving: which account would serve member X on model Y | Before pressing Save | Spare order, live preview |
| UC-G-08 | Go back to the default order | My order made things worse | Spare order, "Reset to default" |
| UC-G-09 | Set the default limit for new accounts in my group | Group sharing habits change | Sharing, "Default limit" |
| UC-G-10 | See the fences the realm admin set (highest limit, biggest gift, margin, ask expiry, allowed sort keys), locked | I cannot save a value and want to know why | Sharing, "Group rules" |
| UC-G-11 | See which models my group can use and through which accounts | A member says "model X does not work" | Sharing, "Models" (new) |
| UC-G-12 | See my group's accounts: status, limit, window use and reset | A member says "my group is full" | Sharing, "Accounts" |
| UC-G-13 | See gifts and asks in my group (read only) | Answer "who gave Priya quota?" | Sharing, "Gifts" and "Asks" |
| UC-G-14 | Read what changed in my group and who did it | Something changed and nobody knows why | Audit |

Group admins never: change a home group, remove a home member, touch other groups, pause accounts, revoke keys,
end gifts, edit bounds, or appoint admins.

## 2. Corrected responsibility table

Columns: R = realm admin (LiteLLM plugin), G = group admin (web client, My group), M = member (web client), KC =
Keycloak console, Cfg = deploy config / env. "-" = not allowed.

| Setting or action | Who | Reason |
|---|---|---|
| Spare order: people tried first | G (own group) | The group knows whose quota it prefers. It only ranks accounts the gate already allows. |
| Spare order: sort strategy | G (own group), from allowed keys | Same. R only limits which keys exist. |
| Allowed sort keys per group | R | Fence. Decides whether a group may rank by owner and so on. |
| Reset a group's order to default | R (emergency only, see section 3) | Safety valve when a group admin saved something bad or has left. |
| Default limit for new accounts | G (own group), within bounds | A sharing habit of the group. Bounds cap it. |
| Bounds: highest limit, per-provider limit, biggest gift, margin, ask expiry | R, per group | They protect owners from their own group admin. |
| Models: which models exist, aliases, routing to providers | R (LiteLLM Models page) | Provider and router wide, not a group matter. |
| Which models a group can use | R (rule per group, if kept) ; G sees it read-only | A group cannot grant itself models. G needs to see it to answer questions. |
| Provider-wide settings (credentials, provider limits, retries, fallbacks) | R (LiteLLM) / Cfg | Affect every group. |
| Router-wide settings (gate, edge, health, alerts, quotas windows) | R / Cfg | Operator concern. |
| Add a new person to a group | G (own group), R via KC | New user belongs to no group yet, no conflict. |
| Invite existing user as ask-only, withdraw invite | G (own group) | User must accept. Grants asking only. |
| Remove an ask-only member | G (own group) | Ends only access the group gave. |
| Remove a home member, change a home group | KC (R) | Moves whose accounts a person uses, touches two groups. |
| Create, rename groups; names, emails, passwords | KC (R) | Identity and realm structure. |
| Appoint or remove group admins | R | Nobody grants themselves rights. |
| Pause or resume an account for everyone | R | Incident action, overrides the owner. |
| Pause own account, set own limit, give, ask, own keys | M | Personal. Unchanged. |
| Keys: revoke any key | R | Security action. |
| Who answers? for anyone | R | Troubleshooting needs every group. G gets only the preview. |
| Account pool and details | R all; G own group read-only | Credentials and provider emails never shown. |
| Gifts and asks | R can end a gift; G read-only | Ending is a correction, stays above the group. |
| People | KC edits; R and G read their scope | One place to edit. |
| Audit log | R all; G own group | Each admin sees their scope. |
| Usage | R all groups; G own group (web client metrics) | One implementation, scoped by role. |
| Gateway health, drift, alerts, no-drop report | R | Operator state. |
| Admin gate (second factor, seats, edge rules) | Cfg | Deploy time, not UI. |

Change from the current proposal: the realm admin no longer edits a group's spare order or default limit as a normal
task. Today the plugin "Groups and rules" page edits them with the group admin's editor, and "Who answers?" has
"Change order". That blurs ownership.

## 3. What to move, remove or add

### Realm admin plugin: move or remove

1. **Spare order editor in Groups and rules: remove.** The group admin owns it. Keep a read-only sentence ("Order set
   by the group admin" or "Default order") and one "Reset to default" button for emergencies.
2. **Default limit in Groups and rules: remove** from the realm form. Group admin owns it. R keeps the bounds.
3. **"Change order" button on Who answers?: remove.** Replace with a read-only order sentence and a link to the
   group's Sharing page is not needed. R only explains.
4. **People page: remove.** It is a read-only copy of Keycloak. Show members as a read-only list inside the Groups
   and rules group tab.
5. **Gifts and asks page: fold into Account pool** (a "Gifts" tab, with "End gift"). Fewer pages.
6. **Usage page: remove.** It is only a link. Make it a sidebar link out to the web client metrics.
7. **Model catalog page: remove.** LiteLLM's own Models page already does this and is the place to edit models.
8. **Gateway health and Drift and alerts and No-drop report: merge into one page "Health and alerts"** (three
   sections). All three are operator state.
9. Result: Who answers?, Account pool (with gifts), Keys, Groups and rules, Audit log, Health and alerts. Six pages
   instead of eleven, plus a Usage link.

### Group admin pages: missing or to fix

1. **Group's own models view: missing.** Add a "Models" section on Sharing: models the group may use, and which
   group accounts serve each (read-only).
2. **Default limit control: missing in the mock** (spec has it, UC-G-09). Add to Sharing.
3. **Members page: exists** (add person, invitations, remove ask-only). Add: separate "Home members" and "Ask-only
   members" lists, each with the group admin's reach shown ("Only an admin can remove a home member"), already in
   the mock for the tooltip. Add a visible "Admins" marker so people know who to ask.
4. **Spare order page: exists.** Keep "Try first" as the first block, since the direction is that the group chooses
   whose quota goes first.
5. **Usage for own group:** reuse the web client metrics with group scope. No new page.
6. Do not add: pause/resume, keys, gifts editing, bounds editing, a second user list. Not needed.

## 4. Open questions

- Does the realm admin need to change a group's order when the group has no admin? Proposed: no. Appoint an admin,
  or use "Reset to default".
- Is "which models a group can use" a per-group rule today? If not, UC-G-11 shows the models served by the group's
  accounts only, with no new rule.
