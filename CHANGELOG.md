# Changelog

## Unreleased

### New
- The Mac app is signed and notarized by Apple: it starts without the quarantine workaround. After this update macOS may
  ask once whether KeyConnect may use its Keychain entry; choose **Always Allow**. You may have to sign in again.

## 0.5.2 (2026-12-31)

### Breaking changes
- Going back to 0.5.1 needs the backup made during the upgrade; setting the version back is not enough.
- A pay-per-use Z.ai key that was connected as a coding plan has to be added again as **Z.ai API**.
- fal.ai, GDC, Microsoft 365 Copilot, Predibase, SageMaker, SageMaker Nova, Vertex AI (beta) and vLLM can't be connected
  any more, because chat never worked with them. Hosted vLLM stays.
- Heroku asks for its API base when you connect it.
- API: a request that names a `previous_response_id` whose earlier messages can't be found is refused on providers without
  a Responses API. It used to be answered without them.
- API: a client's own `x-litellm-call-id` may hold only letters, digits and `. _ : -`.

### New
- Z.ai, Kimi and Gemini plans can be shared: their usage is read after connecting and every 15 minutes. Kimi and Gemini
  could not be tested with a real account.
- **Z.ai API** for pay-per-use keys, with a weekly budget.
- LiteLLM 1.116.0 with GLM 5.4, Qwen4 Max, MiniMax M4 and 14 more providers.

### Fixed
- Claude and MiniMax models on OpenCode Go stream in every format.
- Errors name the provider's real reason, at once, without the account owner's keys, organisation ids or email addresses.
- A key without credit is no longer called wrong.
- A connection the provider had just closed is tried once more instead of failing the request.
- Claude's thinking is kept when it writes two blocks in a row (Responses format).

## 0.5.1 (2026-12-30)

- fix(gateway): **OpenCode Go works.** KeyConnect and LiteLLM each worked out the conversation of a request and never
  told each other, so providers that need one id per conversation refused every request. KeyConnect now settles it once
  and hands it to LiteLLM, which sends it to OpenCode, Fireworks and ChatGPT by itself. People sharing an account never
  share a session, and a client's own id stays on the server.
- fix(gateway): the thinking level reaches providers whose LiteLLM parameter list lacks it, for example GLM and Kimi on
  OpenCode Go. Such requests were refused, also with thinking off.
- fix(accounts): the check of a pasted key asks a chat model, never an embedding model, and tries others before it
  calls the key wrong. Good keys for OpenCode Go and own servers were refused.
- fix(security): a request body can no longer set headers of the provider request (`extra_headers`,
  `organization`, `provider_affinity_header`, `provider_specific_header`): on a shared account a member could pick the owner's
  organization. HTTP headers of clients are forwarded as before.
- fix(gateway): a follow-up by `previous_response_id` keeps its account and conversation on providers without a
  Responses API; token counting looks at the same conversation as the request.
- fix(pi): the pi package names pi's session on every request. Over Chat Completions pi sent none, so conversations that
  start the same way counted as one. Update the package: `pi update`.
- test: every provider that can be connected is checked in the built LiteLLM image before a release.
- Known: Claude, MiniMax and Qwen models on OpenCode Go do not stream except in Claude Code's format, and Gemini 4 Argon
  refuses pi's request for thinking summaries (both in LiteLLM). Models newer than LiteLLM's list are not offered.

## 0.5.0 (2026-12-30)

- fix(desktop): a panel whose web process ended comes back by itself, at the latest when it is opened. The remembered
  account returns as soon as the keychain is unlocked, also during a sign-in. Enter works in the server address.
- fix(web): on phones the website's menu keeps the keyboard inside, and Escape or a tap beside it closes it.
- fix(deploy): the admin sign-in works on an edge without port 80 (`own-certs`): LiteLLM takes `https` from the edge.
- fix(security): the website never becomes another person quietly. When somebody else signs in in the same browser, for
  example through the desktop app, the sign-in page names them and asks; an open page says who is signed in now.
- feat(desktop): starting the app opens its panel, also when signed in. **Open in app** says when the app is open for
  somebody else. A server that cannot be used says why; an error keeps what you typed.
- fix(security): the gateway image replaces `orjson` 3.13.0 (GHSA-8w9h-qcf8-jg86, GHSA-gxwc-9pfr-x84p,
  GHSA-x24x-6cph-g679; no fixed release) with `meteorjson` 3.13.0, Trail of Bits' fork, maintained until 2027-05-31.
  LiteLLM itself is unchanged (1.109.1).
- **BREAKING** feat(sign-in): Keycloak sends no confirmation or password reset mail, and the sign-in page has no
  **Forgot password?**. SMTP is optional (security notices only). Make the first admin's account with
  `jobs admin-password`; a lost password or second check is the same command (`--lost-second-check`).
- feat(invites): **Invite person** gives one link that works once, with no email address; **Team link** is for several
  people; **Used by** shows who joined. Emails typed at sign-up are marked "(not confirmed)". Invitation cards and
  invites by email are gone.
- feat(sign-in): someone who just created an account can add a passkey at once, without typing the new password again.
  `deploy.sh up` gives existing servers the new sign-up flow. A passkey sign-in no longer asks for the passkey twice.
  The offer comes at most once every 30 days, and passkeys get their name by themselves ("Chrome on macOS, ...").
- feat(web): someone who signs up through an invite link lands on the **Desktop app** page.
- feat(sign-in): signing up no longer asks for a username; people sign in with their email. Older usernames keep working
  until the person's Keycloak profile is edited. `deploy.sh up` brings this to existing servers.
- fix(api): a second keyconnect-api without the config folder no longer clears the allowed base hosts and other values
  of `config.yaml`; an API base without a model list is refused; adding a provider while LiteLLM is down says "Try
  again"; API keys show when they were last used; a double-clicked **Create group** no longer logs an error.
- feat(accounts): connecting your own server asks for its input and output price (0 if it costs nothing), so it no longer
  uses up its budget at the highest catalog price. Connect servers added earlier again to enter the price.
- fix(accounts): an API base where nobody answers is refused.
- fix(deploy): after you correct `seed.yaml`, the first `deploy.sh up` works; a YAML mistake says its line and why.
- fix(plugin): the admin site works in two tabs; the audit log shows names and dates instead of ids and timestamps.
- fix(deploy): a mistake in `seed.yaml` is the last log line, and `deploy.sh` prints the error of an unhealthy module.
- fix(plugin): on a server set up from `seed.yaml`, the first admin chooses their group and is listed on People.
- feat(seed): a new server can start from `config/seed.yaml`; `jobs settings-export` writes that file from a running
  server. New docs page "Move to a new server".
- feat(web): metrics are Usage, Performance, Accounts and People; every table sorts and filters from its headings.
- feat(plugin): menu is Groups, People, Accounts, Models, Health, Audit log and Usage; API keys are on People, moved
  and refused requests on Health; group admins are chosen on the person's row.
- **BREAKING** feat(membership): KeyConnect owns people, groups, memberships and roles; Keycloak only signs people
  in. Keycloak groups, the `keyconnect-admin`/`keyconnect-group-admin` realm roles and the `keyconnect.homeGroup` /
  `keyconnect.sharing` attributes are no longer read; changes made in Keycloak's console have no effect.
- **BREAKING** The upgrade imports the existing records once (a database migration; no Keycloak read). Before
  upgrading: stop changing people in Keycloak and wait 5 minutes, and set `KEYCONNECT_FIRST_ADMIN_EMAIL`.
- **BREAKING** Disabling a user in Keycloak no longer blocks their keys: suspend them in the KeyConnect plugin.
  Users disabled before the upgrade become suspended.
- fix(alerts): the "Admin host sign-in failures" alert reads Keycloak's stored login errors through `kc-sessions`
  (new `view-events` realm-management role, applied by realm-sync on `up`/`upgrade`), every `KEYCONNECT_ALERT_INTERVAL_S`.
- fix(litellm): one account deployment deleted by an admin is always recreated paused; the restore rule (recreated
  unpaused, alert) needs 2 or more missing and more than 20%.
- **BREAKING** The Keycloak admin host (`kcadmin.<domain>`, `KEYCONNECT_KC_ADMIN_HOST`), the `keyconnect-events`
  event listener, the 5-minute Keycloak sync and the `kc-sync` service account are removed; two hosts remain.
- feat(group-admins): group admins run their own group in the web client ("My group": Members, Accounts,
  Sharing rules and Activity); realm admins work in the KeyConnect plugin inside LiteLLM. Ships in the same
  release as the membership change above: neither is released alone (the plugin pages replace Keycloak's people
  management).
- feat(sharing): the default spare order is now "Expiring tokens first": the group's spare tokens come from the
  account whose window resets first, then the one with the most room left (0.4 took the most room left only).
  Rollback config: a group admin selects **Most room left first** in My group > Sharing rules (needs the realm admin
  to keep **Most room left** ticked on the plugin's Groups page); no server setting changes.
- fix(accounts): with several api replicas, a failed account removal in LiteLLM is retried once per wait instead of by
  every replica at the same moment.
- Rollback: restore the backup the upgrade took (all three databases), then run 0.4; changes made after the
  upgrade are lost. See docs/deploy.md, "Upgrading to the release that makes KeyConnect the owner of people and
  groups".
- feat(plugin): Models page at scale: sections per maker, search and filters, model drawer, model and route
  connection settings (whole-answer and first-byte timeouts; write-only route headers). Admin model timeouts apply
  per request; client timeouts are ignored.
- feat(plugin): person drawer roles are tag rows; a realm admin replaces group admin in the list, and the last realm
  admin cannot be removed.

## 0.4.0 (2026-12-10)

- fix(deploy): keycloak image waits out Maven Central rate limits (429) on CI
- docs(openspec): archive desktop-remember-servers, sync specs (desktop-client)
- feat(desktop): remember accounts per person and server, switch without signing out
- docs(openspec): archive simplify-ci-workflows, sync specs (release-deployment, protocol-conformance, gateway-runtime)
- ci: two workflows - push CI runs the fast tests, release runs every stack test

## 0.3.0 (2026-12-10)

- docs(agents): always clean up test Docker resources (test-stack slots, keyconnect-sN leftovers, one-off containers)
- fix(desktop): tray menu items can't leave setup before the app is set up
- docs(openspec): archive add-pi-provider-package, sync specs (pi-provider-package new; gateway-runtime, protocol-conformance, release-deployment, web-frontend)
- fix(pi): no secrets or user paths in the repo; e2e locators for the pi snippet
- feat(pi): @blackbelt-technology/pi-keyconnect pi package, published to npm

## 0.2.1 (2026-12-09)

- fix(deploy): fresh installs pull from ghcr.io/blackbelttechnology (module default registry was ghcr.io/keyconnect) (#2)

## 0.2.0 (2026-12-09)

- test(accounts): 6_38 marked known (xfail, non-strict): also fails on develop, intermittent in the full overlay run
- test(accounts): 6_38 reconciles with the other api replicas paused (CI overlays run three)
- ci: one rerun for the flaky account-refresh timing tests (l2-overlays); tasks 10.2/10.3/10.6 verified on CI
- fix(deploy): security review (no open High): signatures before preflight, engine-only offline flag, nginx admin forwarding headers, trusted-proxy parsing, private exports, /auth body cap, per-commit release cache
- test: CI round 1 fixes (replica-aware metadata writes, redis-kc recovery wait, 6_12 spec text, x401 xfail)
- fix(deploy): doubt-review findings: offline upgrade and digests, .env comments, IPv6 binds, migrate edge cases
- feat(deploy): modular server deployment (deploy.sh + examples) replaces the shipped compose stack

## 0.1.8 (2026-12-03)

- fix(desktop, web): popover polish and pi snippet wording

## 0.1.7 (2026-12-03)

- docs: no current-version mentions outside set-version locations (release guard: rollback wording, block crate, testing.md)
- openspec: archive keep-server-on-sign-in; sync desktop-client (+4 requirements, Setup wizard / Settings / asks to sign in again modified) and web-security (+Being local is never trust)
- desktop: keep-server-on-sign-in - sign in again keeps the server and settings (onboarded flag, one 'Sign in to KeyConnect' screen), Change server only on purpose (prefilled, Continue off while unchanged), Sign in as someone else (prompt=login, current session kept until replaced), KeyConnect on this computer (fixed https://kc.localhost:8443 probe: OS-trusted TLS, pinned to loopback, 2 s, 64 KB cap); L2 local-trust guard; generated setup model; Keycloak 26.1+ attached-session sign-out documented
- openspec keep-server-on-sign-in: sign in again keeps the server and settings (one screen), Change server only on purpose, Sign in as someone else (prompt=login), KeyConnect on this computer (fixed https://kc.localhost:8443, OS-trusted cert only), being local is never trust; mockups/local-and-accounts
- mockups: local-and-accounts (approved): local server suggestion on the Server step; sign in again or as someone else keeps the server and settings; Change server only on purpose, prefilled

## 0.1.6 (2026-11-30)

- desktop: fix D1-D5 found by the generated scenarios (icon sprite without inline style for the CSP; queue and ask picker columns minmax(0,1fr) for long names; long emails wrap; focusable labelled body)
- tests: generated scenarios - pairwise desktop world model (L3, 32 of 839,808 worlds) and ask lifecycle state machine (L2, 27 transitions x 3 relations); docs/testing.md with first-run findings D1-D5
- desktop: theme buttons keep 'High contrast' on one line inside the control (segment buttons size to their label, no wrap)

## 0.1.5 (2026-11-27)

- openspec: archive ask-in-app; sync desktop-client, share-requests, identity, quota, gateway-runtime specs (+15 requirements, 15 modified)
- test(E426): test_kpi_insight cleans its fake-clock model insight copies after itself too (up to 72 h ahead, they shadowed test_web_edges' copy once the new L2 files moved both into one CI shard, run 46026808170)
- ask-in-app: ask from the Asks tab with a picker, spare tokens contents, running low, ask across teams
- openspec ask-in-app: ask across teams (keyconnect.homeGroup; ask-only groups: asks and gifts both ways, never spare tokens; gate and routing admit another group's account only through a received gift), more-than-one-team notice; identity, quota, gateway-runtime deltas; mockups M4 wording, M5 picker with an ask-only section
- openspec ask-in-app (was desktop-ask-in-app): ask across teams (keyconnect.homeGroup, ask-only groups: asks and gifts both ways, never spare tokens), routing/gate admit foreign accounts only through received gifts, more-than-one-team notice back in; mockups M4 wording, M5 picker with an ask-only section
- openspec desktop-ask-in-app: more than one team (M4) left out of round one
- openspec desktop-ask-in-app: big teams (top 3 + See all, picker sorted by room and scrolling), one team per person explained in the app (no 403s), askable room; mockups M1-M4, rejected movable-group options off the accepted page
- openspec: desktop-ask-in-app (ask from the Asks tab with the Connect picker, spare tokens contents, running low banner + notifications, less text); mockups/ask-in-app (dark + light, text cuts)
- openspec: archive desktop-keep-login (shipped in 0.1.4); sync desktop-client spec (+7 requirements, Open in app link modified)

## 0.1.4 (2026-11-27)

- desktop: a login start never opens the popover; app-opened popovers wait for the tray icon (desktop-keep-login)
- test(F103): compare the page without the clock-driven 'Updated hh:mm' (minute rolled over in CI run 45835023514); desktop-keep-login design names no version (release guard)
- desktop: keep the login after setup (desktop-keep-login)

## 0.1.3 (2026-11-25)

- release: tags only on develop (a tag on a master-only commit is refused); master only follows published releases: no CI on master pushes; spec release-deployment, docs/deploy.md
- fix: the first catalog run on a fresh stack finds no litellm DNS name yet (LiteLLM starts after the api) and waits for it (converge) instead of failing the run until the next hour
- fix: a LiteLLM replica that booted on the previous model map (fetched before the new map went live, not yet listening at the reload) is re-checked every 15 s for up to 10 min and reloaded (CI run 45614645718: models.dev map on the api, LiteLLM's base map on both replicas); release.yml: gh release flags as a bash array (shellcheck SC2086), ruff line length
- release: master/develop move only after a successful publish (last job branches; a failed or cancelled run moves no branch); a stable version is published as Latest, a pre-release never; spec release-deployment

## 0.1.2 (2026-11-25)

- gateway: the only source with an expired token waits (<= 10 s) for its background refresh instead of refusing the first request after an idle spell (staging: keyconnect_no_room at 10:23:56); ready = this replica's router deployment carries the new token + redis-kc expiry; specs subscription-accounts + gateway-runtime
- doubt review + quota windows: reconcile reads rows around LiteLLM's lists safely (no revoke/remove/recreate of objects committed during the fetch, no unblock of a key suspended on another replica), bounded group re-read; desktop card shows every quota window, unknown usage has no stale percentage, usage poll honours Retry-After (staging 25 h 'Usage unknown')
- web: Verify your download claims only what the release has (unsigned 0.1.1 showed 'installers are signed', an empty GPG fingerprint and a dead public key link); without GPG: a SHA256SUMS check command
- test(X151): the near admin's gate row is written before the LiteLLM edit and moved to edit-1:59 after it, so the api's own 5-minute reconcile landing in between attributes the same admin (CI run 45355273255)
- release notes: macOS first start via xattr -dr com.apple.quarantine (right-click > Open no longer bypasses Gatekeeper on macOS 15+)

## 0.1.1

First release (0.1.0 was never published).

### Features

- Gateway: a thin plugin on unmodified, auto-updated LiteLLM (extension points only); no silent message drops and
  no lost thinking signatures, checked by the recorded protocol conformance suite.
- Subscription accounts: OAuth subscription accounts and API keys connected per user, routed through one key.
- Quota sharing inside Keycloak groups: weekly budgets, share requests ("asks") with answers from the app or a
  notification.
- Identity and security: Keycloak sign-in, a backend-for-frontend web session, security headers, secrets kept out
  of the images.
- Usage KPIs per user; LiteLLM admin from the web client.
- Web client (Vite) and the KeyConnect desktop app (Tauri 2) for macOS, Windows and Linux: tray app, system
  notifications, self-update.
- Server release: `keyconnect-server-0.1.1.tar.gz` (compose stack pinned to image digests, `install.sh`) and offline
  image sets for amd64 and arm64; see docs/deploy.md "Deploy from a release".

- Several accounts per provider with your own names ("Claude", "Claude 2"); the browser and the app show the real
  sign-in result; a refused duplicate names the provider account's email; "Copy sign-in link" for a private window.
- Claude Code compat for Claude subscription accounts (on by default; admin can turn it off) and per-model cooldown
  on a model-specific 429.
- Passkeys as the main sign-in (Touch ID, Windows Hello, phone); password + one-time code stays as fallback.
- Metrics pages and the desktop popover refresh themselves; People lists every group member.

### Unsigned in this release

- macOS .dmg (arm64, x64): no Developer ID, not notarized (ad-hoc signature). First start: `xattr -dr com.apple.quarantine /Applications/KeyConnect.app`, or System Settings > Privacy & Security > Open Anyway (right-click > Open no longer works on macOS 15+).
- Windows Setup.exe and portable .zip (x64, arm64): no Authenticode signature: SmartScreen "Run anyway".
- Linux AppImage and .deb, server bundle and offline image sets: no detached GPG signatures; verify with SHA256SUMS.
- Signed: the app update files (Tauri updater `.sig`) and the container images (cosign keyless).
