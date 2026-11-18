"""quota_headers: provider rate-limit headers -> window readings (quota "Window snapshots from headers and
usage endpoints"; task 7.1, malformed values 7.13). Owned by WP-accounts."""

from keyconnect_plugin.quota_headers import WindowReading, parse

NOW_MS = 1_800_000_000_000


def test_claude_5h_at_52_pct_with_reset_from_headers():
    h = {
        "anthropic-ratelimit-unified-5h-utilization": "0.52",
        "anthropic-ratelimit-unified-5h-reset": "1800003600",
        "anthropic-ratelimit-unified-7d-utilization": "0.1",
        "anthropic-ratelimit-unified-7d-reset": "1800500000",
        "anthropic-ratelimit-unified-status": "allowed",
    }
    assert parse("anthropic_unified", h, NOW_MS) == [
        WindowReading("5h", 52.0, 1_800_003_600_000, 18_000),
        WindowReading("7d", 10.0, 1_800_500_000_000, 604_800),
    ]


def test_header_names_are_case_insensitive():
    h = {"Anthropic-Ratelimit-Unified-5h-Utilization": "0.25", "ANTHROPIC-RATELIMIT-UNIFIED-5H-RESET": "1800003600"}
    assert parse("anthropic_unified", h, NOW_MS) == [WindowReading("5h", 25.0, 1_800_003_600_000, 18_000)]


def test_malformed_value_is_skipped_never_raises():
    h = {
        "anthropic-ratelimit-unified-5h-utilization": "abc",
        "anthropic-ratelimit-unified-5h-reset": "1800003600",
        "anthropic-ratelimit-unified-7d-utilization": "0.3",
        "anthropic-ratelimit-unified-7d-reset": "nope",
    }
    assert parse("anthropic_unified", h, NOW_MS) == []
    assert parse("anthropic_unified", {"anthropic-ratelimit-unified-5h-utilization": "nan"}, NOW_MS) == []
    assert parse("anthropic_unified", {"anthropic-ratelimit-unified-5h-utilization": "-1"}, NOW_MS) == []


def test_used_pct_clamped_to_100():
    h = {"anthropic-ratelimit-unified-5h-utilization": "1.07", "anthropic-ratelimit-unified-5h-reset": "1800003600"}
    assert parse("anthropic_unified", h, NOW_MS)[0].used_pct == 100.0


def test_codex_primary_and_secondary():
    h = {
        "x-codex-primary-used-percent": "41",
        "x-codex-primary-window-minutes": "300",
        "x-codex-primary-reset-after-seconds": "600",
        "x-codex-secondary-used-percent": "12.5",
        "x-codex-secondary-window-minutes": "10080",
        "x-codex-secondary-reset-at": "1800400000",
    }
    assert parse("codex", h, NOW_MS) == [
        WindowReading("5h", 41.0, NOW_MS + 600_000, 18_000),
        WindowReading("7d", 12.5, 1_800_400_000_000, 604_800),
    ]


def test_codex_odd_window_named_in_minutes():
    h = {
        "x-codex-primary-used-percent": "5",
        "x-codex-primary-window-minutes": "45",
        "x-codex-primary-reset-after-seconds": "60",
    }
    assert parse("codex", h, NOW_MS) == [WindowReading("45m", 5.0, NOW_MS + 60_000, 2_700)]


def test_codex_without_window_length_is_skipped():
    h = {"x-codex-primary-used-percent": "5", "x-codex-primary-reset-after-seconds": "60"}
    assert parse("codex", h, NOW_MS) == []


def test_no_headers_or_unknown_kind():
    assert parse("anthropic_unified", {}, NOW_MS) == []
    assert parse("codex", {"content-type": "application/json"}, NOW_MS) == []
    assert parse(None, {"anthropic-ratelimit-unified-5h-utilization": "0.5"}, NOW_MS) == []
    assert parse("nope", {"anthropic-ratelimit-unified-5h-utilization": "0.5"}, NOW_MS) == []
