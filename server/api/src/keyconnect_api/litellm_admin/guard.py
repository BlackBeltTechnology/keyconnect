"""KeyConnect model group guard (litellm-admin), run by every reconcile.

KeyConnect's model groups are the `<family>/*` wildcards; a model name's family is its provider prefix (LiteLLM
provider names folded onto KeyConnect families, as `keyconnect_plugin.capabilities` does; that module needs the
`openai` SDK, which the api image lacks), unknown for bare names. On those groups the guard disables:
- an alias in `router_settings.model_group_alias` whose name and target have known, different families
  (removed from the map; a bare alias onto a KeyConnect group is only logged at info),
- fallback targets of another family than their source (`router_settings.fallbacks`; an entry left empty goes),
- content-modifying guardrails applied by default: not `logging_only` and masking (presidio or a `MASK` action)
  -> `default_on: false`.
Each change is logged at error, audited (`reconcile.guard`) and alerted (`model_group_guard:<kind>:<name>`).
Same-family aliases/fallbacks, blocking or logging-only guardrails and MCP servers are admin-owned, untouched.
The response cache is not checked here (see docs/build-log/WP-sync.md).
"""

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from .client import LiteLLM, LiteLLMError
from .reconcile import _alert

log = logging.getLogger("keyconnect.litellm_admin")


FOLD = {
    "chatgpt": "openai",
    "gemini": "google",
    "kc_gemini_code_assist": "google",
    "github_copilot": "github-copilot",
    "moonshot": "moonshotai",
}


def family(model: str) -> str | None:
    if "/" not in model:
        return None
    prefix = model.split("/", 1)[0]
    return FOLD.get(prefix, prefix)


def _crosses(src: str, target: str) -> bool:
    a, b = family(src), family(target)
    return a is not None and b is not None and a != b


def _target(value: Any) -> str:
    return str(value.get("model") if isinstance(value, dict) else value)


def _masks(params: dict[str, Any]) -> bool:
    modes = params.get("mode")
    if "logging_only" in (modes if isinstance(modes, list) else [modes]):
        return False
    pii = params.get("pii_entities_config") or {}
    return params.get("guardrail") == "presidio" or "MASK" in {str(v).upper() for v in pii.values()}


async def _changed(session: AsyncSession, kind: str, name: str, before: Any, after: Any) -> str:
    change = f"{kind}:{name}"
    log.error("model group guard disabled %s (before %s, after %s)", change, before, after)
    audit.record(
        session,
        actor="keyconnect",
        action="reconcile.guard",
        source="reconcile",
        object_type=kind,
        object_id=name,
        before={"value": before},
        after={"value": after},
    )
    await _alert(session, f"model_group_guard:{change}", {"kind": kind, "name": name, "before": before})
    return change


async def guard(session: AsyncSession, ll: LiteLLM) -> list[str]:
    """One pass; returns the changes (`<kind>:<name>`). LiteLLM errors propagate (the caller rolls back)."""
    current = (await ll.call("GET", "/router/settings")).get("current_values") or {}
    guardrails = (await ll.call("GET", "/v2/guardrails/list")).get("guardrails") or []
    changes: list[str] = []
    update: dict[str, Any] = {}

    aliases = dict(current.get("model_group_alias") or {})
    kept = {}
    for name, value in aliases.items():
        target = _target(value)
        if _crosses(name, target):
            changes.append(await _changed(session, "alias", name, target, None))
            continue
        if family(name) is None and family(target) is not None:
            log.info("model group guard: bare alias %s -> %s left to the admin", name, target)
        kept[name] = value
    if kept != aliases:
        update["model_group_alias"] = kept

    fallbacks = list(current.get("fallbacks") or [])
    new_fallbacks = []
    for entry in fallbacks:
        out = {}
        for src, targets in entry.items():
            same = [t for t in targets if not _crosses(src, t)]
            if same != list(targets):
                changes.append(await _changed(session, "fallback", src, targets, same))
            if same:
                out[src] = same
        if out:
            new_fallbacks.append(out)
    if new_fallbacks != fallbacks:
        update["fallbacks"] = new_fallbacks

    if update:
        body = {"router_settings": update}
        await ll.write(session, "router_settings", "router_settings", "guard", "/config/update", body)
    for g in guardrails:
        params = g.get("litellm_params") or {}
        if params.get("default_on") and _masks(params):
            gid = str(g["guardrail_id"])
            off = {"litellm_params": {"default_on": False}}
            try:
                await ll.write(session, "guardrail", gid, "guard", f"/guardrails/{gid}", off, "PATCH")
            except LiteLLMError as e:  # e.g. the guardrail cannot initialise: still active, the operator must act
                log.error("model group guard could not disable guardrail %s: %s", gid, e)
                await _alert(session, f"model_group_guard:guardrail:{gid}", {"kind": "guardrail", "error": str(e)})
                continue
            changes.append(await _changed(session, "guardrail", gid, g.get("guardrail_name"), "default_on: false"))
    return changes
