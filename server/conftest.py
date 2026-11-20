"""L1 guard for every server test (plugin + api): no real network, ever.

A connection to anything but loopback or a unix socket and LiteLLM's `validate_environment` (it can start a
provider device login) fail the test; a DNS lookup of anything but `localhost` / an IP literal fails like an offline
machine (`socket.gaierror`). Unit tests talk to
in-process fakes (ASGI / mock transports), fakeredis and the throwaway Postgres on 127.0.0.1 only.
"""

import ipaddress
import socket
import sys
from typing import Any

import pytest

_connect, _connect_ex, _getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


class NetworkInTest(RuntimeError):
    pass


class LookupInTest(socket.gaierror):
    """A DNS lookup answers like an offline machine (code that tolerates a failed lookup keeps working)."""


def _local_host(host: Any) -> bool:
    if host in (None, "", "localhost", b"localhost"):
        return True
    h = host.decode() if isinstance(host, bytes) else str(host)
    try:
        ipaddress.ip_address(h.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _local_address(sock: socket.socket, address: Any) -> bool:
    if sock.family == getattr(socket, "AF_UNIX", None):
        return True
    try:
        return ipaddress.ip_address(str(address[0]).split("%", 1)[0]).is_loopback
    except (ValueError, TypeError, IndexError):
        return False


def _guard_connect(sock: socket.socket, address: Any) -> Any:
    if not _local_address(sock, address):
        raise NetworkInTest(f"unit tests may not open network connections: {address!r}")
    return _connect(sock, address)


def _guard_connect_ex(sock: socket.socket, address: Any) -> Any:
    if not _local_address(sock, address):
        raise NetworkInTest(f"unit tests may not open network connections: {address!r}")
    return _connect_ex(sock, address)


def _guard_getaddrinfo(host: Any, *a: Any, **k: Any) -> Any:
    if not _local_host(host):
        raise LookupInTest(socket.EAI_NONAME, f"unit tests may not resolve {host!r}")
    return _getaddrinfo(host, *a, **k)


def _no_validate_environment(*_a: Any, **_k: Any) -> Any:
    raise NetworkInTest("litellm.validate_environment is not allowed in tests (it can call a provider)")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _guard_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guard_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", _guard_getaddrinfo)
    if "litellm" in sys.modules:
        monkeypatch.setattr(sys.modules["litellm"], "validate_environment", _no_validate_environment)
