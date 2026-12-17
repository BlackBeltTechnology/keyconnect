"""Raw HTTP probes (design D8): the request target goes out byte for byte (no client-side path cleaning or
re-encoding), so `//`, `..` and `%2F` reach the edge as sent. TLS with SNI = the probed host; `connect` overrides
where to connect (like curl --resolve); `ca` adds a CA file (an internal CA). Standard library only."""

import http.client
import socket
import ssl
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Target:
    public_url: str
    litellm_admin_host: str
    kc_admin_host: str
    connect: tuple[str, int] | None = None  # override the address to connect to
    ca: str | None = None
    cap_default: int = 1024 * 1024
    cap_inference: int = 32 * 1024 * 1024
    ready_port: int = 4001

    @property
    def scheme(self) -> str:
        return urlsplit(self.public_url).scheme or "https"

    @property
    def host(self) -> str:
        return urlsplit(self.public_url).hostname or ""

    @property
    def port(self) -> int:
        return urlsplit(self.public_url).port or (443 if self.scheme == "https" else 80)

    def host_header(self, host: str) -> str:
        default = 443 if self.scheme == "https" else 80
        return host if self.port == default else f"{host}:{self.port}"


@dataclass
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    error: str = ""

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


def _open(t: Target, host: str, timeout: float) -> socket.socket:
    addr = t.connect or (t.host, t.port)
    sock = socket.create_connection(addr, timeout=timeout)
    if t.scheme == "https":
        ctx = ssl.create_default_context(cafile=t.ca)
        sock = ctx.wrap_socket(sock, server_hostname=host)
    return sock


def request(
    t: Target,
    method: str,
    target: str,
    host: str | None = None,
    headers: dict[str, str] | None = None,
    body: bytes | Iterable[bytes] | None = None,
    declared_length: int | None = None,
    timeout: float = 15,
) -> Response:
    """`body` bytes: Content-Length; an iterable: chunked; `declared_length` alone: a Content-Length header and no
    body (the edge must refuse at once)."""
    host = host or t.host
    lines = [
        f"{method} {target} HTTP/1.1",
        f"Host: {t.host_header(host)}",
        "Connection: close",
        "User-Agent: kcdeploy-verify",
    ]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    chunked = body is not None and not isinstance(body, bytes)
    if isinstance(body, bytes):
        lines.append(f"Content-Length: {len(body)}")
    elif chunked:
        lines.append("Transfer-Encoding: chunked")
    elif declared_length is not None:
        lines.append(f"Content-Length: {declared_length}")
    try:
        sock = _open(t, host, timeout)
    except (OSError, ssl.SSLError) as e:
        return Response(0, error=f"connect failed: {e}")
    try:
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        try:
            if isinstance(body, bytes):
                sock.sendall(body)
            elif chunked:
                for chunk in body:  # type: ignore[union-attr]
                    sock.sendall(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                sock.sendall(b"0\r\n\r\n")
        except OSError:
            pass  # the edge refused mid-body; its answer is still readable
        resp = http.client.HTTPResponse(sock, method=method)
        try:
            resp.begin()
            data = resp.read()
        except (OSError, http.client.HTTPException) as e:
            return Response(0, error=f"no HTTP answer: {e}")
        return Response(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data)
    finally:
        sock.close()


def comment_times(t: Target, target: str, wait: float, limit: float = 30) -> tuple[Response, list[float], str]:
    """GET an event stream; returns (response head, seconds after the request at which each SSE comment line
    arrived, why reading stopped: "" at the end of the stream, else what went wrong). `wait` bounds the time to the
    first byte of each line; `limit` the whole read."""
    host = t.host
    head = (
        f"GET {target} HTTP/1.1\r\nHost: {t.host_header(host)}\r\nConnection: close\r\n"
        "User-Agent: kcdeploy-verify\r\nAccept: text/event-stream\r\n\r\n"
    )
    try:
        sock = _open(t, host, limit)  # a buffering proxy holds even the head back until the stream ends
    except (OSError, ssl.SSLError) as e:
        return Response(0, error=f"connect failed: {e}"), [], ""
    times: list[float] = []
    try:
        t0 = time.monotonic()
        sock.sendall(head.encode("latin-1"))
        resp = http.client.HTTPResponse(sock, method="GET")
        try:
            resp.begin()
        except (OSError, http.client.HTTPException) as e:
            return Response(0, error=f"no HTTP answer: {e}"), [], ""
        r = Response(resp.status, {k.lower(): v for k, v in resp.getheaders()})
        if r.status != 200 or r.headers.get("content-encoding"):
            r.body = resp.read(4096)
            return r, [], ""
        sock.settimeout(wait)
        while time.monotonic() - t0 < limit:
            try:
                line = resp.readline()
            except TimeoutError:
                return r, times, f"no data for {wait:g} s"
            except (OSError, http.client.HTTPException) as e:
                return r, times, f"read failed: {e}"
            if not line:
                return r, times, ""
            if line.startswith(b":"):
                times.append(time.monotonic() - t0)
        return r, times, f"still open after {limit:g} s"
    finally:
        sock.close()
