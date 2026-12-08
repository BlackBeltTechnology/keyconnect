"""Run one module hook (design D3, 4.1): argv without a shell, secrets only in the environment, working directory
the module. The environment is the caller's, plus every resolved setting, plus the module's `env`, plus
KC_DEPLOY_* context (setup dir, module name and dir, hook name)."""

import os
import subprocess

from kcdeploy.errors import DeployError
from kcdeploy.resolve import Plan, Resolved


def environment(plan: Plan, r: Resolved, hook: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update(plan.settings)
    env.update(r.env)
    env.update(
        KC_DEPLOY_SETUP_DIR=str(plan.setup_file.parent),
        KC_DEPLOY_SETUP=plan.name,
        KC_DEPLOY_MODULE=r.module.name,
        KC_DEPLOY_MODULE_DIR=str(r.module.dir),
        KC_DEPLOY_HOOK=hook,
    )
    env.update(extra or {})
    return env


def has(r: Resolved, hook: str) -> bool:
    return hook in r.module.hooks


def run(
    plan: Plan,
    r: Resolved,
    hook: str,
    args: tuple[str, ...] = (),
    capture: bool = False,
    timeout: float | None = None,
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Runs the hook if the module has it (else a no-op success). capture=False streams its output."""
    if hook not in r.module.hooks:
        return subprocess.CompletedProcess([hook], 0, "", "")
    argv = [str(r.module.hooks[hook]), *args]
    try:
        return subprocess.run(
            argv,
            cwd=r.module.dir,
            env=environment(plan, r, hook, extra),
            text=True,
            capture_output=capture,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise DeployError(f"module {r.module.name}: hook {hook} did not finish within {timeout:.0f} s") from None
