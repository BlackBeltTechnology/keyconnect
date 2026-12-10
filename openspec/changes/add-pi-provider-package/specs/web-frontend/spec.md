# Spec Delta

## MODIFIED Requirements

### Requirement: Copy-only tool snippets
"Set up a tool" SHALL offer pi, Claude Code, Codex and OpenAI SDK, each with where the setting lives and a snippet that uses the base URL and the KEYCONNECT_API_KEY environment variable, plus a Copy button. For pi it SHALL first tell the user to install the KeyConnect pi package with `pi install npm:@blackbelt-technology/pi-keyconnect` and sign in with `/login keyconnect` (the server address and a key from this page), or to set `KEYCONNECT_BASE_URL` and `KEYCONNECT_API_KEY` instead; then, as the alternative, the manual `models.json` block under the provider name `keyconnect-manual` (with the existing "use chat completions for <family>" advice for listed families), with the advice to use only one of them. KeyConnect MUST NOT read, write or update any file on the user's computer; the page says "KeyConnect never edits files on your computer."

#### Scenario: pi snippet
- **WHEN** the user selects pi
- **THEN** the snippet shows `pi install npm:@blackbelt-technology/pi-keyconnect` and `/login keyconnect` with the server address to enter, and the `KEYCONNECT_BASE_URL` / `KEYCONNECT_API_KEY` alternative
- **AND** the alternative block shows a `keyconnect-manual` provider with the base URL, `"api": "openai-responses"` and `$KEYCONNECT_API_KEY`, located in `~/.pi/agent/models.json`

#### Scenario: Old pi block
- **WHEN** the user selects pi
- **THEN** the snippet says "Using the KeyConnect pi package? Remove an older `keyconnect` entry from models.json (it clashes with the package's `keyconnect` provider) and start a new conversation after switching."

#### Scenario: Claude Code snippet
- **WHEN** the user selects Claude Code
- **THEN** the snippet sets ANTHROPIC_BASE_URL to the server address without `/v1` and ANTHROPIC_AUTH_TOKEN to `$KEYCONNECT_API_KEY`
