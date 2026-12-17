"""Live prompt-caching harness (change prompt-caching-all-providers 1.1; generalises fix-claude-prompt-caching's
Claude spike). Not collected by pytest; needs real provider accounts, never runs in CI.

pi (in a container) runs the same 4-turn conversation, about 16,000 tokens of appended system prompt, once directly
with pi's own provider login and once through KeyConnect, per provider and dialect. A pi extension records each
request's shape (no message text) and each answer's usage; `report` prints uncached input, cache read and cache write
per turn and the weighted input (uncached + 0.1 x read + 1.25 x write) through KeyConnect against direct. A provider
passes when turns 2 to 4 read the cache and KeyConnect's weighted input is at most 1.5x direct (without a direct run:
turns 2 to 4 read more than 10,000 cached tokens, the spec's automatic-cache scenario).

Works against any KeyConnect (a test-stack slot, local staging, a merged build). Paths and names come from options
or the environment, nothing is fixed (an option wins over its variable):
  --dir        KC_LIVE_DIR         required: private work directory (logs, pi agent dir with the logins; made 0700)
  --container  KC_LIVE_CONTAINER   pi container name (default: "$COMPOSE_PROJECT_NAME-live-pi" on a test slot)
  --base-url   KC_LIVE_BASE_URL    KeyConnect as the container reaches it; the container uses the host network, so
                                   use the address the browser uses (default: $KC_BASE_URL, else
                                   http://localhost:$KEYCONNECT_HTTP_PORT); a `*.localhost` host maps to 127.0.0.1
  --key-file   KC_LIVE_KEY_FILE    file holding the KeyConnect API key for the "kc" runs (KC_LIVE_KEY: the key
                                   itself); the key is never put on a command line
  --ca-file    KC_LIVE_CA_FILE     CA certificate for an https stack with a private CA (staging: `ops/staging.sh ca`)
               KC_LIVE_IMAGE       pi image tag (default: keyconnect-live-pi:<KC_LIVE_PI_VERSION>)
               KC_LIVE_PI_VERSION  pi version installed in the image (default below)

Usage:
  eval "$(ops/test-stack.sh env N)"   # on a test slot; elsewhere pass --base-url and --container
  export KC_LIVE_DIR=<private dir>
  uv run python tests/integration/live_cache.py up            # build the image, start the container
  docker exec -it "$KC_LIVE_CONTAINER" pi                      # once per provider: /login for the direct runs
  uv run python tests/integration/live_cache.py run direct-claude anthropic/claude-haiku-4-5
  uv run python tests/integration/live_cache.py --key-file <file> run kc-claude keyconnect/anthropic/claude-haiku-4-5
  uv run python tests/integration/live_cache.py report kc-claude [direct-claude]
  uv run python tests/integration/live_cache.py seed-claude    # optional: a Claude account from the container's
                                                              # pi login on the slot, prints a key (fix-claude spike)
  uv run python tests/integration/live_cache.py unseed | down
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = pathlib.Path(__file__).resolve().parents[2]
PI_VERSION = os.environ.get("KC_LIVE_PI_VERSION", "1.10.0")
TURNS = [
    "Reply with one word: ready",
    "Name one prime number above 50. One line.",
    "Now name one above 100. One line.",
    "And one above 200. One line.",
]
CTX_TOKENS = 16_000  # appended system prompt, about 4 characters per token
DOCKERFILE = f"""FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git && rm -rf /var/lib/apt/lists/*
RUN npm install -g @earendil-works/pi-coding-agent@{PI_VERSION}
WORKDIR /work
# the mounted pi-keyconnect package (/work/pi-keyconnect) resolves pi's packages from here
RUN G=/usr/local/lib/node_modules/@earendil-works && mkdir -p /work/node_modules/@earendil-works \\
 && ln -s $G/pi-coding-agent $G/pi-coding-agent/node_modules/@earendil-works/* /work/node_modules/@earendil-works/
CMD ["sleep", "infinity"]
"""
# pi extension: per request the payload shape (no text), per answer the usage; to $KC_WIRE_LOG
WIRE_LOG_TS = r"""import { appendFileSync } from "node:fs";
const w = (o: object) => {
  const log = process.env.KC_WIRE_LOG;
  if (log) appendFileSync(log, JSON.stringify({ t: new Date().toISOString(), ...o }) + "\n");
};
function marks(o: unknown, path = "", out: string[] = []): string[] {
  if (Array.isArray(o)) o.forEach((v, i) => marks(v, `${path}[${i}]`, out));
  else if (o && typeof o === "object")
    for (const [k, v] of Object.entries(o)) {
      if (k === "cache_control" || k === "copilot_cache_control") out.push(`${path}.${k}`);
      else marks(v, `${path}.${k}`, out);
    }
  return out;
}
export default function (pi: any) {
  pi.on("before_provider_request", (e: any, ctx: any) => {
    const p = e.payload ?? {};
    w({ ev: "request", provider: ctx?.model?.provider, api: ctx?.model?.api, model: p.model,
        bytes: JSON.stringify(p).length, items: (p.messages ?? p.input ?? []).length, cache: marks(p),
        prompt_cache_key: p.prompt_cache_key ? "set" : undefined });
    return undefined;
  });
  pi.on("after_provider_response", (e: any) => w({ ev: "response", status: e.status }));
  pi.on("message_end", (e: any) => {
    const m = e.message;
    if (m?.role === "assistant") w({ ev: "usage", model: m.model, api: m.api, stop: m.stopReason, usage: m.usage });
  });
}
"""
# what an interactive pi start does in the background (as client/pi-provider-tests install.test.ts): refresh and
# persist the KeyConnect model list, so `pi -p --model keyconnect/...` finds it
REFRESH_MJS = """import { ModelRuntime } from "@earendil-works/pi-coding-agent";
import factory from "/work/pi-keyconnect/src/index.ts";
const dir = "/root/.pi/agent";
const paths = { authPath: `${dir}/auth.json`, modelsPath: `${dir}/models.json` };
const rt = await ModelRuntime.create({ ...paths, refreshOnCreate: false });
factory({ registerProvider: (n, c) => rt.registerProvider(n, c) });
const r = await rt.refresh({ allowNetwork: true });
if (r.errors.size) { console.error(String(r.errors.get("keyconnect")?.message)); process.exit(1); }
"""


OPTIONS = {
    "--dir": "KC_LIVE_DIR",
    "--container": "KC_LIVE_CONTAINER",
    "--base-url": "KC_LIVE_BASE_URL",
    "--key-file": "KC_LIVE_KEY_FILE",
    "--ca-file": "KC_LIVE_CA_FILE",
}


def env(name: str, default: str | None = None) -> str:
    v = os.environ.get(name, default)
    if not v:
        sys.exit(f"{name} is not set (see the module docstring)")
    return v


def work() -> pathlib.Path:
    d = pathlib.Path(env("KC_LIVE_DIR"))
    for sub in ("", "logs", "agent", "agent/extensions"):
        (d / sub).mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def container() -> str:
    if os.environ.get("KC_LIVE_CONTAINER"):
        return os.environ["KC_LIVE_CONTAINER"]
    if not os.environ.get("COMPOSE_PROJECT_NAME"):
        sys.exit("name the pi container: --container or KC_LIVE_CONTAINER (or run on a test slot)")
    return f"{os.environ['COMPOSE_PROJECT_NAME']}-live-pi"


def api_key() -> str:
    path = os.environ.get("KC_LIVE_KEY_FILE")
    return pathlib.Path(path).read_text().strip() if path else os.environ.get("KC_LIVE_KEY", "")


def image() -> str:
    return os.environ.get("KC_LIVE_IMAGE") or f"keyconnect-live-pi:{PI_VERSION}"


def base_url() -> str:
    return (
        os.environ.get("KC_LIVE_BASE_URL")
        or os.environ.get("KC_BASE_URL")
        or f"http://localhost:{env('KEYCONNECT_HTTP_PORT')}"
    )


def sh(*args: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), check=check, text=True, **kw)


def up() -> None:
    d = work()
    sh("docker", "build", "-q", "-t", image(), "-", input=DOCKERFILE, stdout=subprocess.DEVNULL)
    (d / "agent/extensions/kc-wire-log.ts").write_text(WIRE_LOG_TS)
    settings = d / "agent/settings.json"
    s = json.loads(settings.read_text()) if settings.exists() else {}
    s["packages"] = sorted({*s.get("packages", []), "/work/pi-keyconnect"})
    settings.write_text(json.dumps(s, indent=2))
    lines = [
        f"Fact {n}: item {n} belongs to group {n % 17}, costs {n * 7 % 101} units." for n in range(CTX_TOKENS // 14)
    ]
    (d / "logs/ctx.md").write_text("# Reference list\n\n" + "\n".join(lines) + "\n")
    if sh("docker", "inspect", container(), check=False, capture_output=True).returncode == 0:
        print(f"{container()} already runs")
        return
    extra: list[str] = []
    host = urlsplit(base_url()).hostname or ""
    if host.endswith(".localhost"):  # the browser maps *.localhost to loopback; the container's resolver does not
        extra += ["--add-host", f"{host}:127.0.0.1"]
    if os.environ.get("KC_LIVE_CA_FILE"):
        ca = pathlib.Path(os.environ["KC_LIVE_CA_FILE"]).resolve()
        extra += ["-v", f"{ca}:/work/kc-ca.crt:ro", "-e", "NODE_EXTRA_CA_CERTS=/work/kc-ca.crt"]
    sh(
        "docker", "run", "-d", "--name", container(), "--network", "host", *extra,
        "-v", f"{d / 'logs'}:/logs", "-v", f"{d / 'agent'}:/root/.pi/agent",
        "-v", f"{ROOT / 'client/pi-provider'}:/work/pi-keyconnect:ro", image(),
        stdout=subprocess.DEVNULL,
    )  # fmt: skip
    print(f"{container()} up; logins: docker exec -it {container()} pi  (then /login)")


def run(label: str, model: str) -> None:
    d = work()
    log = d / f"logs/wire-{label}.jsonl"
    log.unlink(missing_ok=True)
    session = f"/logs/s-{label}"
    sh("docker", "exec", container(), "rm", "-rf", session)
    e = ["-e", f"KC_WIRE_LOG=/logs/wire-{label}.jsonl", "-e", f"KEYCONNECT_BASE_URL={base_url()}"]
    key_env = {**os.environ, "KEYCONNECT_API_KEY": api_key()}
    if key_env["KEYCONNECT_API_KEY"]:
        e += ["-e", "KEYCONNECT_API_KEY"]  # value from this environment, never on the command line
        sh("docker", "exec", "-i", container(), "sh", "-c", "cat > /work/kc-refresh.mjs", input=REFRESH_MJS)
        sh("docker", "exec", *e, "-w", "/work", container(), "node", "kc-refresh.mjs", env=key_env)
    for n, q in enumerate(TURNS):
        with log.open("a") as f:
            f.write(json.dumps({"ev": "turn", "n": n + 1}) + "\n")
        cont = ["-c"] if n else []
        cmd = ["pi", "-p", *cont, "--append-system-prompt", "/logs/ctx.md", "--model", model, "--session-dir", session]
        r = sh(
            "docker", "exec", *e, container(), *cmd, q, check=False, capture_output=True,
            env=key_env,
        )  # fmt: skip
        last = (r.stdout.strip().splitlines() or [r.stderr.strip()[-300:]])[-1]
        print(f"turn {n + 1}: {last[:120]}")
    report(label, None)


def turns(label: str) -> list[dict]:
    """Usage per turn: every attempt of a turn (pi retries) summed, since each one costs quota; `errors` counts the
    attempts that ended in an error."""
    log = work() / f"logs/wire-{label}.jsonl"
    out: list[dict] = []
    for line in log.read_text().splitlines():
        r = json.loads(line) if line.strip() else {}
        if r.get("ev") == "turn":
            out.append({"input": 0, "cacheRead": 0, "cacheWrite": 0, "errors": 0})
        elif r.get("ev") == "usage" and out:
            for k in ("input", "cacheRead", "cacheWrite"):
                out[-1][k] += r["usage"].get(k, 0)
            out[-1]["errors"] += r.get("stop") == "error"
    return out


def weighted(u: dict) -> float:
    return u.get("input", 0) + 0.1 * u.get("cacheRead", 0) + 1.25 * u.get("cacheWrite", 0)


def report(label: str, direct: str | None) -> bool:
    runs = [(label, turns(label))] + ([(direct, turns(direct))] if direct else [])
    for name, us in runs:
        print(f"\n{name}: turn  uncached  cache read  cache write  weighted  errors")
        for n, u in enumerate(us, 1):
            print(
                f"{'':>{len(name)}}  {n:>4}  {u['input']:>8}  {u['cacheRead']:>10}"
                f"  {u['cacheWrite']:>11}  {weighted(u):>8.0f}  {u['errors']:>6}"
            )
        print(f"{'':>{len(name)}}  total {sum(weighted(u) for u in us):>39.0f}")
    us = runs[0][1]
    later = [u["cacheRead"] for u in us[1:]]
    if any(u["errors"] for _, r in runs for u in r):
        print("\nsome attempts ended in an error (see the wire log)")
    if direct:
        ratio = sum(map(weighted, us)) / max(1.0, sum(map(weighted, runs[1][1])))
        ok = len(us) == len(TURNS) and all(r > 0 for r in later) and ratio <= 1.5
        print(f"\n{label} / {direct} weighted input: {ratio:.2f}x -> {'PASS' if ok else 'FAIL'}")
    else:
        ok = len(us) == len(TURNS) and all(r > 10_000 for r in later)
        print(f"\n{label}: turns 2-4 cache read {later} (no direct run: > 10,000 each) -> {'PASS' if ok else 'FAIL'}")
    return ok


def _world():
    sys.path[:0] = [str(ROOT / "tests/integration"), str(ROOT / "tests/support")]
    import httpx
    from kcfixtures import KcWorld, _env
    from kcstack import LITELLM

    admin = httpx.Client(
        base_url=LITELLM["a"], headers={"Authorization": f"Bearer {_env()['LITELLM_MASTER_KEY']}"}, timeout=30
    )
    return KcWorld(admin)


def seed_claude() -> None:
    """A Claude account holding the container's pi Anthropic login (OAuth token read from the mounted auth.json, never
    printed) and a key for a member of its group; the key is printed for KC_LIVE_KEY."""
    auth = json.loads((work() / "agent/auth.json").read_text())["anthropic"]
    w = _world()
    ben = w.user("ben", "platform")
    w.account(
        "C",
        w.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        models=["anthropic/claude-haiku-4-5"],
        model_name="anthropic/*",
        litellm_params={"model": "anthropic/*", "api_key": auth.get("access") or auth.get("key")},
    )
    key = w.key(ben)
    state = work() / "world.json"
    state.write_text(json.dumps({"deployments": w._deployments, "keys": w._keys, "redis": sorted(w._redis_keys)}))
    state.chmod(0o600)
    print(key)


def unseed() -> None:
    state = work() / "world.json"
    s = json.loads(state.read_text())
    w = _world()
    w._deployments, w._keys, w._redis_keys = s["deployments"], s["keys"], set(s["redis"])
    w.close()
    state.unlink()
    print("removed")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for opt, var in OPTIONS.items():
        p.add_argument(opt, dest=var, help=f"overrides ${var}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("up")
    sub.add_parser("down")
    r = sub.add_parser("run")
    r.add_argument("label")
    r.add_argument("model", help="pi --model, e.g. keyconnect/openai/gpt-5 or openai-codex/gpt-5")
    rep = sub.add_parser("report")
    rep.add_argument("label")
    rep.add_argument("direct", nargs="?")
    sub.add_parser("seed-claude")
    sub.add_parser("unseed")
    a = p.parse_args()
    os.environ.update({var: v for var in OPTIONS.values() if (v := getattr(a, var))})
    if a.cmd == "up":
        up()
    elif a.cmd == "down":
        sh("docker", "rm", "-f", container(), check=False, stdout=subprocess.DEVNULL)
    elif a.cmd == "run":
        run(a.label, a.model)
    elif a.cmd == "report":
        sys.exit(0 if report(a.label, a.direct) else 1)
    elif a.cmd == "seed-claude":
        seed_claude()
    else:
        unseed()


if __name__ == "__main__":
    main()
