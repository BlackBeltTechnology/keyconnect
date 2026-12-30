"""Claude Code compat settings mirror (gateway-runtime "Claude Code compat for Claude subscriptions"): validates
`compat.claudeCode` of the git-managed config file (`KEYCONNECT_CONFIG_FILE`) with the plugin's own parser and
writes it to redis-kc `kc:cfg:compat`, where the LiteLLM plugin re-reads it every few seconds: a change applies
without reconnecting accounts or restarting LiteLLM. Checked at start and every `INTERVAL_S` (file change or a
flushed redis-kc). An invalid section is refused with an error log; the last mirrored settings stay in force
(none mirrored yet: the plugin's defaults, compat on). A server without the config file never writes: another one may
have it.
"""

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Any

import yaml
from keyconnect_plugin.compat import claude_code
from keyconnect_plugin.ledger import keys

log = logging.getLogger("keyconnect.compat")
INTERVAL_S = 30.0
_state: dict[str, Any] = {}


def load(config_file: str | Path) -> claude_code.Settings:
    """`compat.claudeCode` of the config file; missing section = the defaults. ValueError when invalid."""
    data = yaml.safe_load(Path(config_file).read_text()) or {}
    if not isinstance(data, dict):
        raise ValueError("config file is not a mapping")
    compat = data.get("compat") or {}
    if not isinstance(compat, dict):
        raise ValueError("compat must be a mapping")
    return claude_code.parse(compat.get("claudeCode"))


async def mirror(redis: Any, config_file: str | Path) -> bool:
    """Write the validated settings when they differ from redis-kc's copy. False when the section is invalid."""
    try:
        s = load(config_file)
    except FileNotFoundError:
        return True
    except (ValueError, yaml.YAMLError) as e:
        log.error("compat.claudeCode in %s refused, the last mirrored settings stay: %s", config_file, e)
        return False
    value = claude_code.to_json(s)
    if await redis.get(keys.cfg_compat()) != value:
        await redis.set(keys.cfg_compat(), value)
        log.info("compat.claudeCode mirrored: enabled=%s version=%s", s.enabled, s.version)
    return True


async def _loop(redis: Any, config_file: str) -> None:
    while True:
        try:
            await mirror(redis, config_file)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("compat mirror failed; retrying", exc_info=True)
        await asyncio.sleep(INTERVAL_S)


async def start() -> None:
    from keyconnect_plugin.ledger import client as ledger_client

    from .. import settings

    cfg = settings.load()
    r = ledger_client.connect(cfg.redis_url)
    _state["task"] = asyncio.get_running_loop().create_task(_loop(r, cfg.config_file), name="compat-mirror")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
