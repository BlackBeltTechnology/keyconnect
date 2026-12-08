"""Command line: `deploy.sh <command> <setup.toml> [options]`. Exit 0 ok, 1 failed, 2 usage."""

import pathlib
import sys

from kcdeploy import hooks, lifecycle, migrate, resolve, verify
from kcdeploy.errors import DeployError

COMMANDS = {
    "check": "validate the setup and modules, run preflight checks; changes nothing",
    "plan": "show modules, start order, resolved slots (secrets masked), published ports; changes nothing",
    "up": "preflight, start every module in order, wait until healthy, run verify",
    "upgrade": "verify image signatures, back up, then as up (--no-backup: no module backs up, confirmed)",
    "down": "stop every module in reverse order",
    "status": "health of every module",
    "backup": "run every backup hook",
    "verify": "run the edge route contract against the setup's public URL",
    "export": "export <setup.toml> <dir>: each module's resolved runtime configuration into <dir>; starts nothing",
    "migrate": "write your own setup from an existing .env (migrate <.env> <target dir>)",
}
EXAMPLES = "docs/deploy/examples/README.md"


def usage(problem: str = "") -> int:
    lines = [f"deploy: {problem}"] if problem else []
    lines.append("usage: deploy.sh <command> <setup.toml> [options]")
    lines += [f"  {name:<8} {doc}" for name, doc in COMMANDS.items()]
    lines.append(f"setups: start from an example in {EXAMPLES}")
    print("\n".join(lines), file=sys.stderr)
    return 2


def say(text: str) -> None:
    print(text, flush=True)


def print_plan(p: resolve.Plan) -> None:
    say(f"setup: {p.name} ({p.setup_file})")
    for w in p.warnings:
        say(f"warning: {w}")
    say("modules (start order; down runs in reverse):")
    for i, r in enumerate(p.modules, 1):
        hs = ", ".join(r.module.hooks) or "no hooks"
        say(f"  {i}. {r.module.name}  [{hs}]  {r.module.dir}")
    say("slots:")
    for name in sorted(p.slots):
        s = p.slots[name]
        say(f"  {name} = {p.mask(s.value)}  ({s.provider})")
    ports = [(port, r.module.name) for r in p.modules for port in r.publishes]
    say("published:" if ports else "published: nothing")
    for port, name in ports:
        say(f"  {port} ({name})")


def preflight(p: resolve.Plan) -> None:
    lifecycle.check_offline_set(p)
    for r in p.modules:
        res = hooks.run(p, r, "preflight", capture=True)
        if res.returncode != 0:
            detail = p.mask((res.stderr or res.stdout).strip()) or f"exit {res.returncode}"
            raise DeployError(f"module {r.module.name}: preflight failed: {detail}")


def cmd_check(p: resolve.Plan) -> int:
    for w in p.warnings:
        say(f"warning: {w}")
    preflight(p)
    say(f"check: ok ({len(p.modules)} modules, {len(p.slots)} slots)")
    return 0


def cmd_plan(p: resolve.Plan) -> int:
    print_plan(p)
    return 0


def cmd_down(p: resolve.Plan) -> int:
    lifecycle.down(p)
    say(f"down: {len(p.modules)} modules stopped")
    return 0


def cmd_status(p: resolve.Plan) -> int:
    rows = lifecycle.status(p)
    for name, ok, detail in rows:
        say(f"  {'healthy ' if ok else 'UNHEALTHY'}  {name}: {detail}")
    return 0 if all(ok for _, ok, _ in rows) else 1


def cmd_backup(p: resolve.Plan) -> int:
    n = lifecycle.backup(p)
    if not n:
        raise DeployError("no module has a backup hook")
    say(f"backup: {n} backup hooks ran")
    return 0


def _verify_or_stop_edge(p: resolve.Plan) -> None:
    if not any(verify.EDGE_SLOT in r.module.provides for r in p.modules):
        say("verify: no module provides route-contract (no edge in this setup); skipped")
        return
    verify.verify(p, stop_edge_on_failure=True)


def cmd_up(p: resolve.Plan) -> int:
    lifecycle.up(p, _verify_or_stop_edge)
    return 0


def cmd_upgrade(p: resolve.Plan, no_backup: bool = False) -> int:
    lifecycle.upgrade(p, _verify_or_stop_edge, allow_no_backup=no_backup)
    return 0


def cmd_verify(p: resolve.Plan) -> int:
    verify.verify(p)
    return 0


def cmd_migrate(rest: list[str]) -> int:
    if len(rest) != 2:
        return usage("usage: migrate <.env> <target dir>  (the old install's .env, an empty directory)")
    try:
        setup = migrate.migrate(rest[0], rest[1])
    except DeployError as e:
        print(f"deploy: {e}", file=sys.stderr)
        return 1
    say(f"migrate: wrote {setup} (and .env next to it, the secrets)")
    say("next, from the old install's directory, once the old stack is still up:")
    say(f"  deploy.sh plan {setup}        # review: services, slots, published ports")
    say(f"  deploy.sh upgrade {setup}     # back up, then replace the old containers (same volumes)")
    return 0


def cmd_export(p: resolve.Plan, args: list[str]) -> int:
    out = pathlib.Path(args[0]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)  # the exported configs hold every secret
    n = 0
    for r in p.modules:
        if hooks.has(r, "export"):
            res = hooks.run(p, r, "export", args=(str(out),))
            if res.returncode != 0:
                raise DeployError(f"module {r.module.name}: export failed (exit {res.returncode})")
            n += 1
    say(f"export: {n} modules wrote their configuration to {out}")
    return 0


HANDLERS = {
    "check": cmd_check,
    "plan": cmd_plan,
    "up": cmd_up,
    "upgrade": cmd_upgrade,
    "down": cmd_down,
    "status": cmd_status,
    "backup": cmd_backup,
    "verify": cmd_verify,
    "export": cmd_export,
}
OPTIONS = {"upgrade": {"--no-backup": "no_backup"}}  # there is deliberately no option to skip verify
POSITIONAL = {"export": 1}  # commands taking arguments after the setup


def main(argv: list[str]) -> int:
    if not argv:
        return usage()
    command, rest = argv[0], argv[1:]
    if command not in COMMANDS:
        return usage(f"unknown command '{command}'")
    if command == "migrate":
        return cmd_migrate(rest)
    if not rest:
        return usage(f"'{command}' needs the path of your <setup.toml>")
    if command not in HANDLERS:
        return usage(f"'{command}' is not implemented yet")
    allowed, opts = OPTIONS.get(command, {}), {}
    n = POSITIONAL.get(command, 0)
    if len(rest) - 1 < n:
        return usage(f"'{command}' needs {n} more argument(s): {COMMANDS[command]}")
    if n:
        opts["args"] = rest[1 : 1 + n]
    for o in rest[1 + n :]:
        if o not in allowed:
            return usage(f"unknown option '{o}' for '{command}'")
        opts[allowed[o]] = True
    try:
        return HANDLERS[command](resolve.plan(rest[0]), **opts)
    except DeployError as e:
        print(f"deploy: {e}", file=sys.stderr)
        return 1
