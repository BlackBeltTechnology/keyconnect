"""5.1/5.3/5.4 (L1): every contract check passes on a correct fake edge and each broken rule is reported by name
with the failing request."""

import pytest
from fake_edge import Edge

from kcdeploy import verify
from kcdeploy.verify.checks import Ctx
from kcdeploy.verify.probe import Target, request


def ctx_for(edge: Edge, logs=True) -> Ctx:
    t = Target(
        public_url=f"http://kc.test:{edge.port}",
        litellm_admin_host="gateway.kc.test",
        connect=("127.0.0.1", edge.port),
        cap_default=1_000_000,
        cap_inference=32_000_000,
    )
    return Ctx(t, (lambda: "\n".join(edge.log)) if logs else None)


def failed(results) -> dict[str, list[str]]:
    return {r.rule: r.failures for r in results if not r.ok}


def test_raw_target_reaches_the_edge_unchanged():
    with Edge() as e:
        t = ctx_for(e).target
        assert request(t, "GET", "/api/web/./me").status == 404
        assert request(t, "GET", "/api/web/accounts%2Fx").status == 400


def test_correct_edge_passes_every_rule():
    with Edge() as e:
        assert failed(verify.run(ctx_for(e))) == {}


@pytest.mark.parametrize(
    ("broken", "rule", "needle"),
    [
        ("forward-management", "management-paths", "POST /key/generate"),
        ("log-query", "log-redaction", "kc-canary-"),
        ("log-join-token", "log-redaction", "/join/"),
        ("skip-gate", "admin-gate", "GET /ui/ (Host gateway.kc.test)"),
        ("open-internal", "internal-paths", "GET /internal/authz"),
        ("no-dot-check", "path-cleaning", "/api/web/./me"),
        ("no-cap", "body-caps", "POST /api/web/keys"),
        ("loose-v1", "inference-allowlist", "POST /v1x/responses"),
        ("gate-gets-only-get", "admin-writes", "POST /key/generate (Host gateway.kc.test)"),
        ("forward-mcp", "management-paths", "POST /mcp"),
        ("forward-mcp", "management-paths", "POST /github/mcp"),
        ("forward-mcp", "management-paths", "GET /mcp-rest/tools/list"),
        ("plugin-on-main", "plugin-paths", "GET /kc-plugin/ (Host kc.test)"),
        ("skip-gate", "plugin-paths", "GET /kc-plugin/ (Host gateway.kc.test)"),
    ],
)
def test_each_break_is_reported_as_its_rule(broken, rule, needle):
    with Edge(broken=frozenset({broken})) as e:
        f = failed(verify.run(ctx_for(e)))
    assert rule in f, f
    assert any(needle in x for x in f[rule]), f[rule]


def test_without_a_logs_hook_redaction_fails():
    with Edge() as e:
        f = failed(verify.run(ctx_for(e, logs=False)))
    assert list(f) == ["log-redaction"] and "logs hook" in f["log-redaction"][0]


def test_size_units():
    assert verify.size("32MB", 0) == 32_000_000
    assert verify.size("1MiB", 0) == 1_048_576
    assert verify.size("2048", 0) == 2048
    assert verify.size("lots", 7) == 7
    # nginx client_max_body_size / Traefik: k, m, g are binary (nginx docs: "1m" = 1 MiB)
    assert verify.size("32m", 0) == 32 * 1024**2
    assert verify.size("1k", 0) == 1024
    assert verify.size("1g", 0) == 1024**3


def _gate_down(edge: Edge):
    """Stops the fake's auth service; returns the restore callable (design: the check restarts it)."""

    def down():
        edge.api_down = True

        def restore():
            edge.api_down = False

        return restore

    return down


def test_gate_down_probe_restores_the_auth_service_for_later_checks():
    with Edge() as e:
        ctx = ctx_for(e)
        ctx.gate_down = _gate_down(e)
        assert failed(verify.run(ctx)) == {}
        assert e.api_down is False


def test_admin_hosts_open_with_auth_service_down_is_reported():
    with Edge(broken=frozenset({"fail-open"})) as e:
        ctx = ctx_for(e)
        ctx.gate_down = _gate_down(e)
        f = failed(verify.run(ctx))
    assert set(f) == {"admin-gate"}, f
    assert any("auth service down" in x for x in f["admin-gate"])


def test_logs_without_the_probe_requests_do_not_prove_redaction():
    with Edge() as e:
        ctx = ctx_for(e)
        ctx.logs = lambda: "GET /healthz 200\n"  # some other edge's log, not ours
        f = failed(verify.run(ctx))
    assert set(f) == {"log-redaction"}, f
    assert "probe requests" in f["log-redaction"][0]


def test_leak_in_a_long_log_line_is_shown_in_the_report():
    with Edge() as e:
        ctx = ctx_for(e)
        ctx.logs = lambda: "x" * 500 + f" GET /api/web/auth/callback?code={ctx.canary} 200 " + "y" * 500
        f = failed(verify.run(ctx))
    assert set(f) == {"log-redaction"}, f
    assert ctx.canary in f["log-redaction"][0]
    assert len(f["log-redaction"][0]) < 400


def test_verify_ca_and_connect_come_from_settings_relative_to_the_setup(tmp_path, make_setup):
    from deploytest import module_toml

    from kcdeploy import resolve

    p = make_setup(
        {"edge": module_toml("edge", {"route-contract": "edge"})},
        settings={
            "KEYCONNECT_PUBLIC_URL": "https://kc.localhost:8443",
            "KEYCONNECT_VERIFY_CA": "root.crt",
            "KEYCONNECT_VERIFY_CONNECT": "127.0.0.1:8443",
        },
    )
    t = verify.target(resolve.plan(p))
    assert t.ca == str(tmp_path / "root.crt")
    assert t.connect == ("127.0.0.1", 8443) and t.host == "kc.localhost" and t.port == 8443


def test_logs_without_paths_still_prove_redaction_by_their_lines():
    """Amended rule (task 1.3): logging the path is optional (Traefik logs no query-free path). One line per probe
    request without path or query counts as the probes being logged."""
    with Edge() as e:
        ctx = ctx_for(e)
        ctx.logs = lambda: "".join(f'{{"status":{s},"method":"GET"}}\n' for s in (200, 302, 401, 404))
        assert failed(verify.run(ctx)) == {}


def test_error_log_leak_during_an_upstream_failure_is_reported():
    """7.6: a Caddy without the global error-log redaction leaks only when an upstream fails; the gate-down probe
    carries the canary, so log-redaction (which runs after it) sees the error line."""
    with Edge(broken=frozenset({"error-log-leak"})) as e:
        ctx = ctx_for(e)
        ctx.gate_down = _gate_down(e)
        f = failed(verify.run(ctx))
    assert set(f) == {"log-redaction"}, f
    assert ctx.canary in f["log-redaction"][0]


def test_event_stream_rule_passes_when_comments_arrive_as_sent():
    """fix-desktop-reconnecting 2.1: /api/public/stream-check comments reach the client as they are written."""
    with Edge() as e:
        f = failed(verify.run(ctx_for(e)))
    assert "event-stream" not in f, f


@pytest.mark.parametrize(
    ("broken", "needle"),
    [
        ("buffer-stream", "The event stream is buffered by a proxy: turn response buffering off for /api/app/events"),
        ("compress-stream", "compressed"),
        ("stall-stream", "stopped"),
        ("no-stream-check", "GET /api/public/stream-check"),
    ],
)
def test_event_stream_rule_reports_a_buffering_edge(monkeypatch, broken, needle):
    from kcdeploy.verify import checks

    monkeypatch.setattr(checks, "STREAM_WAIT_S", 0.5)
    with Edge(broken=frozenset({broken})) as e:
        f = failed(verify.run(ctx_for(e)))
    assert "event-stream" in f, f
    assert any(needle in x for x in f["event-stream"]), f["event-stream"]
