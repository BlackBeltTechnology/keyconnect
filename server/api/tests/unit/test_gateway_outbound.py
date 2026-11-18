"""WP-gateway L1: outbound fetch guard (gateway-runtime "Outbound fetch guard", tasks 3.56, 3.92)."""

import asyncio
import logging
import ssl

import httpx
import pytest
from keyconnect_api import outbound

POLICY = outbound.Policy(hosts=frozenset({"models.dev", "api.example.com"}), max_bytes=1000)


class Net:
    def __init__(self, addrs: dict[str, list[str]], handler=None):
        self.addrs, self.seen = addrs, []
        self.handler = handler or (lambda req: httpx.Response(200, json={"ok": True}))

    async def resolve(self, host: str) -> list[str]:
        return self.addrs[host]

    def transport(self) -> httpx.MockTransport:
        def h(req: httpx.Request) -> httpx.Response:
            self.seen.append(req)
            return self.handler(req)

        return httpx.MockTransport(h)


def fetch(net: Net, url: str, policy: outbound.Policy = POLICY):
    return asyncio.run(outbound.fetch(url, policy, resolver=net.resolve, transport=net.transport()))


@pytest.mark.parametrize("addr", ["169.254.169.254", "::1", "fd00::5", "10.0.0.5", "127.0.0.1"])
def test_private_addresses_refused_without_connecting(addr, caplog):
    """#E164: allowlisted host resolving to a non-public address: refused, logged, 0 connections."""
    net = Net({"models.dev": [addr]})
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"), pytest.raises(outbound.OutboundRefused):
        fetch(net, "https://models.dev/api.json")
    assert net.seen == []
    assert "models.dev" in caplog.text


def test_any_private_address_in_the_answer_refuses(caplog):
    net = Net({"models.dev": ["93.184.216.34", "10.0.0.5"]})
    with pytest.raises(outbound.OutboundRefused):
        fetch(net, "https://models.dev/api.json")
    assert net.seen == []


@pytest.mark.parametrize("url", ["http://models.dev/api.json", "https://evil.example.org/x"])
def test_plain_http_and_unlisted_hosts_refused(url, caplog):
    net = Net({"models.dev": ["93.184.216.34"], "evil.example.org": ["93.184.216.34"]})
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"), pytest.raises(outbound.OutboundRefused):
        fetch(net, url)
    assert net.seen == [] and caplog.records


def test_connection_goes_to_the_validated_address():
    """DNS rebinding: the request is sent to the validated IP with the original Host and SNI name."""
    net = Net({"models.dev": ["93.184.216.34"]})
    r = fetch(net, "https://models.dev/api.json?x=1")
    assert r.status_code == 200
    req = net.seen[0]
    assert req.url.host == "93.184.216.34" and req.url.scheme == "https" and req.url.query == b"x=1"
    assert req.headers["host"] == "models.dev"
    assert req.extensions["sni_hostname"] == "models.dev"


def test_ipv6_address_is_bracketed():
    net = Net({"models.dev": ["2606:4700::1"]})
    fetch(net, "https://models.dev/a")
    assert net.seen[0].url.host == "2606:4700::1"


def test_redirect_not_followed(caplog):
    """#X118: a 302 to the same host is not followed; the fetch fails and is logged."""
    net = Net({"models.dev": ["93.184.216.34"]}, lambda req: httpx.Response(302, headers={"location": "/other"}))
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"), pytest.raises(outbound.OutboundFailed):
        fetch(net, "https://models.dev/api.json")
    assert len(net.seen) == 1 and "redirect" in caplog.text


def test_invalid_tls_refused(caplog):
    """#X118: a certificate that does not verify fails the fetch and is logged."""

    def bad_cert(req):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]", request=req)

    net = Net({"api.example.com": ["93.184.216.34"]}, bad_cert)
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"), pytest.raises(outbound.OutboundFailed):
        fetch(net, "https://api.example.com/usage")
    assert "api.example.com" in caplog.text


def test_tls_verification_is_on():
    ctx = outbound.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


@pytest.mark.parametrize("size,ok", [(1000, True), (1001, False)])
def test_size_cap(size, ok):
    net = Net({"models.dev": ["93.184.216.34"]}, lambda req: httpx.Response(200, content=b"x" * size))
    if ok:
        assert len(fetch(net, "https://models.dev/a").content) == size
    else:
        with pytest.raises(outbound.OutboundFailed):
            fetch(net, "https://models.dev/a")


def test_gzip_body_returned_decoded():
    import gzip

    net = Net(
        {"models.dev": ["93.184.216.34"]},
        lambda req: httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b'{"a":1}')),
    )
    assert fetch(net, "https://models.dev/a").json() == {"a": 1}


def test_e394_five_internal_addresses_five_refusals_no_connection(caplog):
    """10.37 (#E394): 169.254.169.254, 127.0.0.1, ::1, fd00::1, ::ffff:10.0.0.5 -> 0 connections, 5 refusal lines."""
    addrs = ["169.254.169.254", "127.0.0.1", "::1", "fd00::1", "::ffff:10.0.0.5"]
    net = Net({"models.dev": []})
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"):
        for a in addrs:
            net.addrs["models.dev"] = [a]
            with pytest.raises(outbound.OutboundRefused):
                fetch(net, "https://models.dev/api.json")
    assert net.seen == []
    assert len([r for r in caplog.records if "refused" in r.getMessage()]) == 5


def test_e397_provider_host_on_the_litellm_container_ip_refused(caplog):
    """10.40 (#E397): an external fetch whose host resolves to the LiteLLM container (Docker network) is refused:
    the internal allowlist is not applied to external fetches."""
    net = Net({"api.example.com": ["172.18.0.7"]})
    with caplog.at_level(logging.WARNING, "keyconnect.outbound"), pytest.raises(outbound.OutboundRefused):
        fetch(net, "https://api.example.com/v1/usage")
    assert net.seen == [] and "api.example.com" in caplog.text
