"""Security review 14.2 M4: every provider call (token, refresh, device code, exchange, usage, model list, identity)
goes through the outbound guard (`outbound.fetch`): hosts of the definition's own URLs only, https only, every
resolved address public, no redirects, size cap. The Copilot `api_base` from the exchange answer must be https on
the definition's `apiBaseHosts` before it is written to LiteLLM."""

import json

import httpx
import pytest
from keyconnect_api.accounts import definitions, oauth
from keyconnect_api.accounts.oauth import ProviderClient, ProviderError
from pydantic import ValidationError

PUBLIC = ["93.184.216.34"]


def _resolver(addrs: list[str]):
    async def resolve(host: str) -> list[str]:
        resolve.hosts.append(host)  # type: ignore[attr-defined]
        return addrs

    resolve.hosts = []  # type: ignore[attr-defined]
    return resolve


class Recorder:
    def __init__(self, answer: httpx.Response):
        self.answer, self.requests = answer, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer


def client(answer: httpx.Response, addrs=PUBLIC) -> tuple[ProviderClient, Recorder]:
    rec = Recorder(answer)
    return ProviderClient(transport=httpx.MockTransport(rec), resolver=_resolver(addrs)), rec


def with_(d: definitions.Definition, **paths) -> definitions.Definition:
    raw = d.model_dump(by_alias=True, mode="json")
    for dotted, v in paths.items():
        node = raw
        *head, last = dotted.split(".")
        for k in head:
            node = node[k]
        node[last] = v
    return definitions.parse(raw)


SHIPPED = definitions.shipped()


@pytest.mark.parametrize(
    "field,value",
    [
        ("identity.url", "http://api.github.com/user"),
        ("quota.usageUrl", "http://api.github.com/copilot_internal/user"),
        ("models.url", "http://169.254.169.254/latest"),
    ],
)
def test_definition_urls_must_be_https(field, value):
    raw = SHIPPED["copilot"].model_dump(by_alias=True, mode="json")
    section, key = field.split(".")
    raw[section] = (raw.get(section) or {"url": "https://x"}) | {key: value}
    with pytest.raises(ValidationError):
        definitions.parse(raw)


def test_every_shipped_url_is_https_and_exchange_bases_are_allowlisted():
    for d in SHIPPED.values():
        assert all(h and "." in h for h in oauth.provider_hosts(d)), d.id
        if d.deployment.api_base_from_exchange:
            assert d.deployment.api_base_hosts, d.id


async def test_provider_host_resolving_to_a_private_address_is_refused_before_connecting():
    p, rec = client(httpx.Response(200, json={"five_hour": {}}), addrs=["10.0.0.7"])
    with pytest.raises(ProviderError) as e:
        await p.usage(SHIPPED["claude"], "tok")
    assert e.value.kind == "retry" and rec.requests == []


async def test_calls_connect_to_the_validated_address_and_keep_the_host_name():
    p, rec = client(httpx.Response(200, json={"five_hour": {"utilization": 1.0}}))
    await p.usage(SHIPPED["claude"], "tok")
    (req,) = rec.requests
    assert req.url.host == PUBLIC[0] and req.headers["host"] == httpx.URL(SHIPPED["claude"].quota.usage_url).host
    assert req.extensions["sni_hostname"] == req.headers["host"]


async def test_redirects_are_not_followed():
    p, rec = client(httpx.Response(302, headers={"location": "http://169.254.169.254/"}))
    with pytest.raises(ProviderError):
        await p.models(SHIPPED["claude"], "tok", None)
    assert len(rec.requests) == 1


async def test_token_calls_go_through_the_guard_with_their_form_body():
    p, rec = client(httpx.Response(200, json={"access_token": "at", "refresh_token": "rt2", "expires_in": 60}))
    t = await p.refresh(SHIPPED["claude"], "rt")
    assert t.access == "at"
    (req,) = rec.requests
    assert req.url.host == PUBLIC[0]
    body = req.content.decode()
    sent = json.loads(body) if body.startswith("{") else dict(x.split("=", 1) for x in body.split("&"))
    assert sent["grant_type"] == "refresh_token" and sent["refresh_token"] == "rt"


async def test_a_url_outside_the_definitions_hosts_is_refused():
    p, rec = client(httpx.Response(200, json={}))
    with pytest.raises(ProviderError):
        await p._send(SHIPPED["claude"], "GET", "https://metadata.internal.example/x")
    assert rec.requests == []


@pytest.mark.parametrize(
    "base,ok",
    [
        ("https://api.individual.githubcopilot.com", True),
        ("https://api.business.githubcopilot.com/", True),
        ("http://api.individual.githubcopilot.com", False),
        ("https://evil.example.com", False),
        ("https://githubcopilot.com.evil.example", False),
        ("https://user@api.githubcopilot.com", False),
    ],
)
async def test_copilot_api_base_from_the_exchange_is_validated(base, ok):
    answer = {"token": "tid=1;exp=2", "expires_at": 2_000_000_000, "endpoints": {"api": base}}
    p, _ = client(httpx.Response(200, json=answer))
    if ok:
        assert (await p.exchange(SHIPPED["copilot"], "gho_x")).api_base == base
    else:
        with pytest.raises(ProviderError):
            await p.exchange(SHIPPED["copilot"], "gho_x")


async def test_test_overlay_hosts_may_resolve_privately_only_when_listed():
    """L2 overlays serve the fake OAuth app on the compose network (`KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS`)."""
    d = with_(SHIPPED["claude"], **{"quota.usageUrl": "https://fake-oauth:9443/api/oauth/usage"})
    ok = httpx.Response(200, json={"five_hour": {"utilization": 1.0}})
    rec = Recorder(ok)
    p = ProviderClient(transport=httpx.MockTransport(rec), resolver=_resolver(["172.18.0.5"]))
    with pytest.raises(ProviderError):
        await p.usage(d, "tok")
    p = ProviderClient(
        transport=httpx.MockTransport(rec), resolver=_resolver(["172.18.0.5"]), private_hosts=frozenset({"fake-oauth"})
    )
    await p.usage(d, "tok")
    assert len(rec.requests) == 1
