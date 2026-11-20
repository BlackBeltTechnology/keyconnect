"""LiteLLM provider snapshot (network blocked) and the user base-URL policy, incl. the strategy's request check."""

import json
import socket

import fakeredis
import litellm
import pytest
from keyconnect_plugin import basehost, providers
from keyconnect_plugin.hooks import KeyConnectHandler
from keyconnect_plugin.ledger import keys


def test_snapshot_reads_litellms_static_data_with_the_network_blocked(monkeypatch):
    asked: list[str] = []
    real = litellm.get_llm_provider

    def spy(model, *a, **k):
        asked.append(model.split("/")[0])
        with pytest.raises(providers.NetworkBlocked):  # inside the snapshot nothing can reach a network
            socket.create_connection(("93.184.216.34", 443))
        with pytest.raises(providers.NetworkBlocked):
            litellm.validate_environment("groq/x")
        return real(model, *a, **k)

    monkeypatch.setattr(litellm, "get_llm_provider", spy)
    snap = providers.snapshot()
    assert snap["litellm_version"] == "1.109.1"
    p = snap["providers"]
    assert len(p) == len(litellm.provider_list)
    assert not {"chatgpt", "github_copilot"} & set(asked)  # LiteLLM's own logins are never touched
    assert p["groq"]["chat"] and p["groq"]["fields"][0]["key"] == "api_key"
    assert not p["pg_vector"]["chat"]
    assert p["publicai"]["base_url"].startswith("https://") and p["publicai"]["api_key_env"] == "PUBLICAI_API_KEY"
    assert socket.getaddrinfo is not providers._blocked  # restored after the block


def test_no_network_restores_on_error():
    before = socket.socket.connect
    with pytest.raises(ValueError), providers.no_network():
        raise ValueError
    assert socket.socket.connect is before


@pytest.mark.parametrize(
    ("url", "addrs", "allowed", "ok"),
    [
        ("https://api.example.com/v1", ["93.184.216.34"], [], True),
        ("http://api.example.com/v1", ["93.184.216.34"], [], False),  # https only
        ("https://lan.example.com", ["192.168.1.9"], [], False),  # RFC 1918
        ("https://x.example.com", ["127.0.0.1"], [], False),  # loopback (rebinding)
        ("https://x.example.com", ["169.254.169.254"], [], False),  # link-local / metadata
        ("https://redis-kc:6379", [], [], False),  # compose service name
        ("https://user:pw@api.example.com", ["93.184.216.34"], [], False),
        ("ftp://api.example.com", ["93.184.216.34"], [], False),
        ("https://10.0.0.5", [], [], False),
        ("http://10.0.0.5:11434", [], ["10.0.0.0/24"], True),  # CIDR allowlist, http allowed
        ("http://ollama:11434", ["10.1.1.1"], ["ollama"], True),  # host allowlist
        ("http://gpu1.lab.corp", ["10.1.1.2"], [".lab.corp"], True),  # suffix allowlist
        ("http://gpu1.other.corp", ["10.1.1.2"], [".lab.corp"], False),
        ("https://nowhere.example.com", [], [], False),  # does not resolve
    ],
)
def test_base_url_policy(url, addrs, allowed, ok):
    assert (basehost.refused(url, addrs, allowed) is None) is ok


async def test_check_resolves_the_host_now():
    async def resolver(host):
        return {"good.example.com": ["93.184.216.34"], "evil.example.com": ["10.0.0.1"]}[host]

    assert await basehost.check("https://good.example.com", [], resolver) is None
    assert await basehost.check("https://evil.example.com", [], resolver)


async def test_strategy_rechecks_a_user_endpoint_before_each_request():
    h = KeyConnectHandler()
    h._r = fakeredis.FakeAsyncRedis(decode_responses=True)
    dep = {"model_info": {"kc_user_urls": ["api_base"]}, "litellm_params": {"api_base": "http://10.0.0.5:11434"}}
    assert await h._base_refused(dep)
    await h.r.set(keys.cfg_base_hosts(), json.dumps(["10.0.0.0/24"]))
    assert await h._base_refused(dep) is None
    assert await h._base_refused({"model_info": {}, "litellm_params": {"api_base": "http://10.0.0.5"}}) is None
