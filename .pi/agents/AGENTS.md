# .pi/agents

Project subagents (pi `Agent` tool `subagent_type` = file name without `.md`).

| File | Purpose |
|---|---|
| `docs-sync.md` | `@fast` docs subagent: runs `ops/docs-impact.py`, reads the diff and specs, edits only `docs/` (not research/build-log/vendor) and `README.md`, gates on `tests/release/test_docs_site.py` + docs-impact exit 0, reports pages changed and open questions. Spawned per root AGENTS.md "Docs" rule. See change: group-admins-and-admin-plugin. |
