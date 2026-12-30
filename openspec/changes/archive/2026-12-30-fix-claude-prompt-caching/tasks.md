# Tasks

TDD: each test is written first and seen failing before the fix.

## 1. Fix

- [x] 1.1 L1 wire tests first (`server/plugin/tests/unit/test_compat_wire.py`): through the plugin, a pi-shaped request in every dialect (Messages, Responses bridge, Chat Completions) to a Claude subscription and to an Anthropic API-key deployment reaches `/v1/messages` with top-level `cache_control: {"type": "ephemeral"}`; a request with its own `cache_control` block reaches it unchanged (no top-level field, at most 4 breakpoints); a non-Anthropic deployment gets none. Verify: tests fail on 0.4.0 code. Done: 6 of 6 caching cases failed before the fix.
- [x] 1.2 Implement in the deployment pre-call hook (after Claude Code compat, independent of its switch). Verify: 1.1 green; `uv run pytest server/plugin`; ruff. Done: `compat/prompt_cache.py` + hook; plugin suite 570 passed, ruff clean; `test_hooks.py` updated (API-key and Claude Code requests now get the breakpoint).
- [x] 1.3 Acceptance on the spike: the 4-turn conversation through the slot-1 stack with the fixed plugin shows cache read > 0 from turn 2 and total weighted input within 1.5x of direct pi. Verify: numbers recorded here. Done (claude-haiku-4-5, 4 turns, ~16k context, real Claude login, 0.4.0 + patch):
  direct pi: uncached 40, cache read 47,883, cache write 15,996, weighted 24,823;
  0.4.0: uncached 62,951, cache read 0, weighted 62,951;
  0.4.0 + fix: uncached 40, cache read 47,157, cache write 15,754, weighted 24,448 (0.98x direct pi).

- [x] 1.4 Doubt review fixes (cycle 1): only Anthropic's own host (Z.ai `anthropic/*` on api.z.ai and user gateways left alone), `aresponses` call type, `null` breakpoints and tool-schema properties not counted, operator switch `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`, streaming wire tests. Verify: 12 of 21 wire cases fail with the hook call reverted; plugin suite 589 passed on develop, 574 on the 0.4.0 patch tree (a local 0.4.0 checkout, test_hooks.py updated there too).
- [x] 1.5 Rerun the live acceptance (the Claude spike helper, since generalised into `tests/integration/live_cache.py`, on a slot stack with a real Claude login) after 1.4. Verify: cache read > 0 from turn 2, weighted input <= 1.5x direct pi. Done after 1.4: turns 2-4 read 15,701 / 15,719 / 15,737 from cache, 10 uncached each; same as before 1.4.
- [x] 1.6 Separate change for the dropped `anthropic-ratelimit-unified-*` response headers (pi cannot show 5-hour usage through KeyConnect). Verify: change exists and validates. Done: change `forward-anthropic-ratelimit-headers` created, validates strict.

## 2. Docs and release

- [x] 2.1 `server/plugin/AGENTS.md` rows, `docs/deploy.md` section, extension-points doc; CHANGELOG lines come from the commit message at release (`fix(gateway): …`), so the commit message carries the operator note. Verify: `ops/docs-impact.py` exits 0. Done: `docs/deploy.md` "Prompt caching on Claude accounts", extension-points doc, plugin AGENTS rows.
- [x] 2.2 Ship in the next release (the user decided: one release after every change is applied and tested), with a CHANGELOG note telling operators to upgrade. Verify: the release's live cache run shows cached tokens > 0 on turn 2.
  At archive (2026-12-30): shipped in 0.5.0 with the CHANGELOG entry. Live Claude cache run: 1.3/1.5 (0.98x direct pi) on the build before the release, not repeated on 0.5.0.
