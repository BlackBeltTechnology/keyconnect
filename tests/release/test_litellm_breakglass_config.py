"""LiteLLM's master-key (env credential) UI login is off on the live proxy; the image also ships a break-glass config,
identical except that it turns the login back on, for a temporary loopback-only instance (docs/deploy.md section 8;
litellm-admin "Break-glass and bootstrap access"). LiteLLM checks `disable_env_credential_login is True`, so the
value must be a YAML boolean, never an os.environ/ string."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "ops/litellm/config.yaml"
DOCKERFILE = ROOT / "ops/litellm/Dockerfile"


def test_live_config_turns_env_credential_login_off():
    general = yaml.safe_load(CONFIG.read_text())["general_settings"]
    assert general["disable_env_credential_login"] is True


def test_image_ships_the_break_glass_config_with_only_that_setting_flipped():
    docker = DOCKERFILE.read_text()
    m = re.search(r"sed '([^']+)' /app/keyconnect-config\.yaml > /app/keyconnect-breakglass\.yaml", docker)
    assert m, "Dockerfile must derive /app/keyconnect-breakglass.yaml from the live config"
    expr = m.group(1)
    assert expr == "s/disable_env_credential_login: true/disable_env_credential_login: false/"
    live = CONFIG.read_text()
    glass = live.replace("disable_env_credential_login: true", "disable_env_credential_login: false")
    assert yaml.safe_load(glass)["general_settings"]["disable_env_credential_login"] is False
    assert {k: v for k, v in yaml.safe_load(glass).items() if k != "general_settings"} == {
        k: v for k, v in yaml.safe_load(live).items() if k != "general_settings"
    }


def test_break_glass_procedure_documented():
    deploy = (ROOT / "docs/deploy.md").read_text()
    assert "/app/keyconnect-breakglass.yaml" in deploy and "127.0.0.1:14000:4000" in deploy
