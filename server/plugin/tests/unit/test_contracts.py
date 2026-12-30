"""Wave-0 contracts: ledger key registry and event (de)serialisation."""

import json
import re

import pytest
from keyconnect_plugin import clock, events
from keyconnect_plugin.ledger import client, keys


def test_every_key_is_namespaced_unique_and_buildable():
    patterns = keys.all_patterns()
    assert len(patterns) == len(set(patterns))
    for name, spec in keys.SPECS.items():
        assert spec.pattern.startswith(keys.PREFIX), name
        ids = {p: f"<{p}>" for p in re.findall(r"{(\w+)}", spec.pattern)}
        assert getattr(keys, name)(**ids) == spec.pattern.replace("{", "<").replace("}", ">")
        assert spec.writer and spec.readers and spec.doc


def test_ops_reference_known_keys():
    for op, spec in keys.OPS.items():
        assert op.startswith("kc_")
        assert set(spec.keys) <= set(keys.SPECS), op


def test_shared_constants_agree():
    assert keys.test_clock() == clock.OFFSET_KEY
    assert events.REQUEST_STREAM == "kc:stream:requests"
    assert client.url({client.URL_ENV: "redis://x:1/0"}) == "redis://x:1/0"


def test_ledger_url_has_no_compose_default():
    """modular-server-deployment: no image falls back to a compose service name."""
    with pytest.raises(client.MissingLedgerUrl, match=client.URL_ENV):
        client.url({})


def test_request_event_round_trip():
    ev = events.RequestEvent(
        request_id="c1",
        ts_ms=1_700_000_000_000,
        user_id="u1",
        group_id="g1",
        model="anthropic/claude-sonnet-4-5",
        dialect=events.Dialect.RESPONSES,
        status_class=events.StatusClass.SUCCESS,
        account_id="a1",
        source=events.Source.GIFT,
        gift_id="gf1",
        streamed=True,
        input_tokens=10,
        cost_list_usd=0.25,
        cost_estimate=True,
        ttft_ms=120,
        route_ms=1.25,
        sticky=True,
        pinned=True,
    )
    fields = ev.to_fields()
    assert fields["v"] == "1" and fields["streamed"] == "1" and "cost_actual_usd" not in fields
    assert all(isinstance(v, str) for v in fields.values())
    assert events.RequestEvent.from_fields(fields) == ev


def test_signal_round_trip_and_unknown_fields_ignored():
    sig = events.Signal(kind=events.SignalKind.COOLDOWN, account_id="a1", ts_ms=5, reason="429", until_ms=65)
    assert events.Signal.from_fields(sig.to_fields() | {"future": "x"}) == sig


def test_newer_version_is_rejected():
    fields = events.Signal(kind=events.SignalKind.REFRESH, account_id="a", ts_ms=1).to_fields() | {"v": "2"}
    with pytest.raises(ValueError):
        events.Signal.from_fields(fields)


def test_app_event_sse_frame():
    frame = events.AppEvent(7, events.AppEventType.ASK_RECEIVED, {"ask_id": "k"}).to_sse()
    assert frame == 'id: 7\nevent: ask.received\ndata: {"ask_id":"k"}\n\n'
    assert json.loads(events.publish_payload(user_id="u", event_id=7)) == {"user_id": "u", "event_id": 7}
    assert all(c.value.startswith("kc:chan:") for c in events.Channel)
    assert events.AppEventType.ACCOUNTS_PAUSED == "accounts.paused"  # WP-sync, one owner notification


def test_logout_token_replay_key():
    # security review 14.2 L3: one key per logout-token jti, outliving the 2-minute iat window
    assert keys.api_logout_jti(jti="j-1") == "kc:api:logoutjti:j-1"
    spec = keys.SPECS["api_logout_jti"]
    assert spec.type is keys.KeyType.STRING and spec.ttl_s is not None and spec.ttl_s > 2 * 120 and not spec.durable


def test_passkey_offer_key():
    assert keys.api_passkey_offered(user_id="u-1") == "kc:api:passkeyoffered:u-1"
    spec = keys.SPECS["api_passkey_offered"]
    assert spec.type is keys.KeyType.STRING and spec.ttl_s == 30 * 86400 and not spec.durable


def test_login_binding_key():
    # BFF sign-in: the states still pending for one browser binding (`__Host-kc-login`), as long as a login record
    assert keys.api_login_binding(binding="b-1") == "kc:api:loginbind:b-1"
    spec = keys.SPECS["api_login_binding"]
    assert spec.type is keys.KeyType.SET and spec.ttl_s == keys.SPECS["api_login_txn"].ttl_s and not spec.durable
