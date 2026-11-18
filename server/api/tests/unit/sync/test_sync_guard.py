"""L1: KeyConnect model group guard in reconcile (litellm-admin): cross-family aliases and fallbacks and
content-modifying default-on guardrails are disabled, logged, audited and alerted; same-family aliases and
fallbacks, bare aliases, logging-only guardrails and MCP servers are left alone (5.90, 5.91)."""

import logging

from keyconnect_api.db.models import AuditEvent, OperatorAlert
from keyconnect_api.litellm_admin import guard
from sqlalchemy import select

MASK = {"default_on": True, "pii_entities_config": {"EMAIL": "MASK"}}
PII_MASK = {"guardrail": "presidio", "mode": "pre_call", **MASK}
PII_LOG = {"guardrail": "presidio", "mode": "logging_only", **MASK}


def _seed(fake):
    fake.router_settings = {
        "model_group_alias": {
            "claude-best": "anthropic/claude-sonnet-4-5",
            "anthropic/best": "openai/gpt-4.1",
            "best": {"model": "openai/gpt-4.1", "hidden": False},
        },
        "fallbacks": [
            {"anthropic/claude-sonnet-4-5": ["anthropic/claude-haiku-4-5", "openai/gpt-4.1"]},
            {"openai/gpt-4.1": ["openai/gpt-4.1-mini"]},
            {"anthropic/claude-opus-4-1": ["openai/gpt-4.1"]},
        ],
    }
    fake.guardrails = {
        "g-mask": {"guardrail_id": "g-mask", "guardrail_name": "pii-mask", "litellm_params": dict(PII_MASK)},
        "g-log": {"guardrail_id": "g-log", "guardrail_name": "pii-log", "litellm_params": dict(PII_LOG)},
    }


async def _rows(sessions):
    async with sessions() as s:
        audit = list((await s.execute(select(AuditEvent).where(AuditEvent.action == "reconcile.guard"))).scalars())
        alerts = list((await s.execute(select(OperatorAlert.incident))).scalars())
    return audit, alerts


async def test_cross_family_alias_fallback_and_masking_guardrail_disabled(sessions, litellm, fake_litellm, caplog):
    """X149 (5.91) + spec "Cross-family fallback": PII mask + cross-family alias/fallbacks disabled, each logged +
    alerted; logging-only guardrail, same-family alias/fallback and the bare alias untouched."""
    _seed(fake_litellm)
    caplog.set_level(logging.INFO, "keyconnect.litellm_admin")
    async with sessions() as s:
        changes = await guard.guard(s, litellm)
        await s.commit()
    rs = fake_litellm.router_settings
    assert rs["model_group_alias"] == {
        "claude-best": "anthropic/claude-sonnet-4-5",
        "best": {"model": "openai/gpt-4.1", "hidden": False},
    }
    assert rs["fallbacks"] == [
        {"anthropic/claude-sonnet-4-5": ["anthropic/claude-haiku-4-5"]},
        {"openai/gpt-4.1": ["openai/gpt-4.1-mini"]},
    ]
    assert fake_litellm.guardrails["g-mask"]["litellm_params"]["default_on"] is False
    assert fake_litellm.guardrails["g-log"]["litellm_params"] == PII_LOG
    assert sorted(changes) == [
        "alias:anthropic/best",
        "fallback:anthropic/claude-opus-4-1",
        "fallback:anthropic/claude-sonnet-4-5",
        "guardrail:g-mask",
    ]
    audit, alerts = await _rows(sessions)
    assert sorted(a.object_id for a in audit) == sorted(c.split(":", 1)[1] for c in changes)
    assert sorted(alerts) == sorted(f"model_group_guard:{c}" for c in changes)
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 4
    assert any("bare alias best" in r.getMessage() for r in caplog.records if r.levelno == logging.INFO)


async def test_admin_owned_same_family_things_survive_three_reconciles(sessions, litellm, fake_litellm):
    """X148 (5.90): same-family alias + fallback (and no MCP call at all) -> unchanged over 3 passes, 0 audit."""
    fake_litellm.router_settings = {
        "model_group_alias": {"claude-best": "anthropic/claude-sonnet-4-5"},
        "fallbacks": [{"anthropic/claude-sonnet-4-5": ["anthropic/claude-haiku-4-5"]}],
    }
    before = {k: v for k, v in fake_litellm.router_settings.items()}
    for _ in range(3):
        async with sessions() as s:
            assert await guard.guard(s, litellm) == []
            await s.commit()
    assert fake_litellm.router_settings == before
    assert not [c for c in fake_litellm.calls if c[0] != "GET"]
    assert not [c for c in fake_litellm.calls if "mcp" in c[1]]
    assert await _rows(sessions) == ([], [])


async def test_second_pass_is_quiet_and_alert_stays_single(sessions, litellm, fake_litellm):
    _seed(fake_litellm)
    for _ in range(2):
        async with sessions() as s:
            await guard.guard(s, litellm)
            await s.commit()
    audit, alerts = await _rows(sessions)
    assert len(audit) == 4 and len(alerts) == 4


async def test_refused_guardrail_patch_is_alerted_and_the_rest_still_applies(sessions, litellm, fake_litellm):
    """LiteLLM refuses the PATCH (e.g. guardrail cannot initialise): error alert, no audit for it; the alias and
    fallback fixes of the same pass are kept."""
    _seed(fake_litellm)
    fake_litellm.fail["/guardrails/g-mask"] = 422
    async with sessions() as s:
        changes = await guard.guard(s, litellm)
        await s.commit()
    assert "guardrail:g-mask" not in changes and len(changes) == 3
    assert "anthropic/best" not in fake_litellm.router_settings["model_group_alias"]
    audit, alerts = await _rows(sessions)
    assert len(audit) == 3 and "model_group_guard:guardrail:g-mask" in alerts
