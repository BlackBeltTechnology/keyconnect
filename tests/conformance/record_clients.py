"""Record what real client CLIs send (golden fixtures, protocol-conformance "Golden fixtures from real clients", 4.2).

Usage (slot stack up, `eval "$(ops/test-stack.sh env N)"`):
    uv run python tests/conformance/record_clients.py claude-code <dir with node_modules/.bin/claude>
    uv run python tests/conformance/record_clients.py codex <dir with node_modules/.bin/codex>

The CLI talks straight to the fake provider (no gateway): turn 1 is answered with signed thinking + a tool call,
the CLI runs the tool and sends turn 2, which the fake answers with text. Every request body (and the client's
identifying headers) lands in `fixtures/clients/<client>.json`; `test_client_replay.py` replays them through the
gateway. The CLIs are not dependencies of the suite: install them in a throwaway directory
(`npm i --prefix /tmp/x @anthropic-ai/claude-code@<v>` / `@openai/codex@<v>`), with a throwaway HOME.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

import httpx
from streams import claude_sse, responses_sse

HERE = pathlib.Path(__file__).parent
FAKE = f"http://127.0.0.1:{os.environ.get('KC_PORT_FAKE', '19000')}"
SIG = "EqQBCkgIBhABGAIiQRecordedSignature" + "q" * 40 + "=="
KEEP_HEADERS = ("user-agent", "anthropic-version", "anthropic-beta", "x-app", "originator", "openai-beta")


def _cli_version(binary: pathlib.Path) -> str:
    return subprocess.run([binary, "--version"], capture_output=True, text=True, check=False).stdout.strip()


def record(client: str, prefix: str) -> None:
    binary = pathlib.Path(prefix) / "node_modules" / ".bin" / ("claude" if client == "claude-code" else "codex")
    fake = httpx.Client(base_url=FAKE, timeout=10)
    fake.post("/_reset")
    with tempfile.TemporaryDirectory() as home:
        work = pathlib.Path(home) / "work"
        work.mkdir()
        (work / "notes.txt").write_text("the answer is 42\n")
        env = {**os.environ, "HOME": home, "DISABLE_TELEMETRY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        if client == "claude-code":
            read = {
                "type": "tool_use",
                "id": "toolu_rec1",
                "name": "Read",
                "input": {"file_path": str(work / "notes.txt")},
            }
            thinking = {"type": "thinking", "thinking": "I should read the file.", "signature": SIG}
            fake.post("/_control", json={"model": "*", "sse": claude_sse([thinking, read]), "times": 1})
            env |= {"ANTHROPIC_BASE_URL": FAKE, "ANTHROPIC_API_KEY": "sk-recording", "MAX_THINKING_TOKENS": "1024"}
            cmd = [binary, "-p", "Read notes.txt and tell me the answer.", "--model", "claude-sonnet-4-5"]
            cmd += ["--allowedTools", "Read"]
        else:
            call = {
                "type": "function_call",
                "id": "fc_rec1",
                "call_id": "call_rec1",
                "name": "shell",
                "arguments": json.dumps({"command": ["cat", "notes.txt"]}),
            }
            fake.post("/_control", json={"model": "*", "sse": responses_sse("gpt-5", [call]), "times": 1})
            # turn 2 gets the fake's default stream (not Responses-shaped): only its request matters here
            config = pathlib.Path(home) / ".codex"
            config.mkdir()
            (config / "config.toml").write_text(
                'model = "gpt-5"\nmodel_provider = "kc"\n'
                f'[model_providers.kc]\nname = "kc"\nbase_url = "{FAKE}/v1"\n'
                'env_key = "KC_KEY"\nwire_api = "responses"\n'
            )
            env |= {"KC_KEY": "sk-recording"}
            cmd = [
                binary,
                "exec",
                "--skip-git-repo-check",
                "-s",
                "read-only",
                "Run cat notes.txt and tell me the answer.",
            ]
        out = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=180, check=False)
        log = fake.get("/_requests").json()
    requests = [
        {
            "path": r["path"],
            "headers": {k: v for k, v in r["headers"].items() if k.lower() in KEEP_HEADERS},
            "body": json.loads(json.dumps(r["body"]).replace(str(work), "/WORK").replace(home, "/HOME")),
        }
        for i, r in enumerate(log)
        if i == 0 or r["body"] != log[i - 1]["body"]  # a CLI's retries of the same request are recorded once
    ]
    doc = {"client": client, "version": _cli_version(binary), "exit": out.returncode, "requests": requests}
    (HERE / "fixtures" / "clients").mkdir(parents=True, exist_ok=True)
    (HERE / "fixtures" / "clients" / f"{client}.json").write_text(json.dumps(doc, indent=1) + "\n")
    print(client, doc["version"], "exit", out.returncode, [r["path"] for r in requests], out.stderr[-500:])


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2])
