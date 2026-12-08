"""`verify`: the edge route contract against a setup's public URL (spec edge-route-contract, design D8/D9).

Inputs come from settings: KEYCONNECT_PUBLIC_URL (required), KEYCONNECT_LITELLM_ADMIN_HOST / KEYCONNECT_KC_ADMIN_HOST
(default gateway./kcadmin. + host), KEYCONNECT_VERIFY_CONNECT (host:port to connect to instead of DNS),
KEYCONNECT_VERIFY_CA (CA file, e.g. an internal CA), KEYCONNECT_BODY_CAP_DEFAULT / _INFERENCE, KEYCONNECT_READY_PORT.
Edge logs come from the `logs` hooks of the modules that provide `route-contract`.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from kcdeploy import hooks, lifecycle
from kcdeploy.errors import DeployError
from kcdeploy.resolve import Plan
from kcdeploy.verify.checks import CHECKS, Ctx
from kcdeploy.verify.probe import Target

EDGE_SLOT = "route-contract"
UNITS = {
    **{"": 1, "B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3},
    **{"K": 1024, "M": 1024**2, "G": 1024**3},  # nginx (client_max_body_size): one letter = binary
}


@dataclass(frozen=True)
class Result:
    rule: str
    failures: list[str]

    @property
    def ok(self) -> bool:
        return not self.failures


def size(text: str, default: int) -> int:
    """Caddy-style sizes (go-humanize): "32MB" = 32 * 10^6 bytes, "1MiB" = 2^20; nginx style "32m" = 32 * 2^20; a
    bare number is bytes. The probe declares cap + 1 MiB, so it must know the edge's real cap."""
    m = re.fullmatch(r"\s*(\d+)\s*([KMG]i?B|[KMG]|B)?\s*", text or "", re.I)
    if not m:
        return default
    return int(m.group(1)) * UNITS[(m.group(2) or "").upper()]


def target(plan: Plan) -> Target:
    s = plan.settings
    url = s.get("KEYCONNECT_PUBLIC_URL", "")
    if not url:
        raise DeployError("verify needs KEYCONNECT_PUBLIC_URL (the public URL of the main host)")
    probe = Target(url, "", "")
    connect = None
    if s.get("KEYCONNECT_VERIFY_CONNECT"):
        h, _, p = s["KEYCONNECT_VERIFY_CONNECT"].rpartition(":")
        connect = (h.strip("[]"), int(p))
    return Target(
        public_url=url,
        litellm_admin_host=s.get("KEYCONNECT_LITELLM_ADMIN_HOST") or f"gateway.{probe.host}",
        kc_admin_host=s.get("KEYCONNECT_KC_ADMIN_HOST") or f"kcadmin.{probe.host}",
        connect=connect,
        ca=str(plan.setup_file.parent / s["KEYCONNECT_VERIFY_CA"]) if s.get("KEYCONNECT_VERIFY_CA") else None,
        cap_default=size(s.get("KEYCONNECT_BODY_CAP_DEFAULT", ""), 1000**2),
        cap_inference=size(s.get("KEYCONNECT_BODY_CAP_INFERENCE", ""), 32 * 1000**2),
        ready_port=int(s.get("KEYCONNECT_READY_PORT") or 4001),
    )


def run(ctx: Ctx, report: Callable[[Result], None] | None = None) -> list[Result]:
    results = []
    for name, check in CHECKS:
        r = Result(name, check(ctx))
        results.append(r)
        if report:
            report(r)
    return results


def edge_logs(plan: Plan, since: str) -> Callable[[], str] | None:
    edges = [r for r in plan.modules if EDGE_SLOT in r.module.provides and hooks.has(r, "logs")]
    if not edges:
        return None

    def read() -> str:
        time.sleep(1)  # let the edge flush its log lines
        return "".join(lifecycle.logs_since(plan, r, since) for r in edges)

    return read


def print_result(r: Result) -> None:
    print(f"  {'ok  ' if r.ok else 'FAIL'}  {r.rule}", flush=True)
    for f in r.failures:
        print(f"          {f}", flush=True)


def verify(plan: Plan, stop_edge_on_failure: bool = False) -> list[Result]:
    t = target(plan)
    since = lifecycle.now_rfc3339()
    lifecycle.say(f"verify: edge contract against {t.public_url}")
    results = run(Ctx(t, edge_logs(plan, since)), print_result)
    failed = [r for r in results if not r.ok]
    if failed:
        if stop_edge_on_failure:
            lifecycle.down(plan, only=lambda r: EDGE_SLOT in r.module.provides)
            lifecycle.say("verify failed: the edge modules were stopped, nothing is reachable from outside")
        raise DeployError(f"edge contract failed: {', '.join(r.rule for r in failed)}")
    lifecycle.say(f"verify: all {len(results)} rules passed")
    return results
