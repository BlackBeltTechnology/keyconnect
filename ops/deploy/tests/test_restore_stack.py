"""10.5: restore_stack.py merges a setup's exported module configs into the throwaway restore stack: the data
and application services only (no edge, no backup service, no jobs), an internal network, no published ports,
the backup image as the `restore` tool service, fresh volumes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "restore_stack.py"


def module(d: Path, name: str, services: dict, volumes: dict | None = None) -> None:
    (d / f"{name}.yaml").write_text(json.dumps({"name": "keyconnect", "services": services, "volumes": volumes or {}}))


def build(tmp_path: Path, **extra) -> dict:
    d = tmp_path / "modules"
    d.mkdir()
    module(
        d,
        "postgres",
        {
            "postgres": {
                "image": "postgres:18",
                "ports": ["5432:5432"],
                "volumes": [{"type": "volume", "source": "pgdata", "target": "/var/lib/postgresql"}],
            }
        },
        {"pgdata": {"name": "keyconnect_pgdata"}},
    )
    module(d, "redis", {"redis": {"image": "redis:8"}})
    module(d, "redis-kc", {"redis-kc": {"image": "redis:8"}})
    module(d, "keycloak", {"keycloak": {"image": "kc:1", "ports": ["8080:8080"]}})
    module(d, "keyconnect-api", {"keyconnect-api": {"image": "api:1", "environment": {"A": "1"}}})
    module(d, "litellm", {"litellm": {"image": "litellm:1"}})
    module(d, "edge-caddy", {"proxy": {"image": "caddy", "ports": ["443:443"]}})
    module(d, "backup", {"backup": {"image": "backup:1", "environment": {"PGHOST": "postgres", "PGPASSWORD": "pw"}}})
    module(d, "migrate", {"migrate": {"image": "api:1"}})
    for name, services in extra.items():
        module(d, name, services)
    out = tmp_path / "stack.yaml"
    r = subprocess.run([sys.executable, str(SCRIPT), str(d), str(out)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(out.read_text())


def test_only_data_and_app_services_on_an_internal_network(tmp_path):
    s = build(tmp_path)
    assert set(s["services"]) == {"postgres", "redis", "redis-kc", "keycloak", "keyconnect-api", "litellm", "restore"}
    assert s["networks"]["default"]["internal"] is True
    assert all("ports" not in svc for svc in s["services"].values())
    assert s["services"]["keyconnect-api"]["environment"] == {"A": "1"}


def test_restore_tool_is_the_backup_image_and_volumes_are_fresh(tmp_path):
    s = build(tmp_path)
    r = s["services"]["restore"]
    assert r["image"] == "backup:1" and r["environment"]["PGPASSWORD"] == "pw" and r["profiles"] == ["tool"]
    assert "name" not in s["volumes"]["pgdata"]  # project-scoped: never the deployment's keyconnect_pgdata
    assert "name" not in s


def test_missing_service_fails(tmp_path):
    d = tmp_path / "modules"
    d.mkdir()
    module(d, "postgres", {"postgres": {"image": "postgres:18"}})
    r = subprocess.run(
        [sys.executable, str(SCRIPT), str(d), str(tmp_path / "o.yaml")], capture_output=True, text=True, check=False
    )
    assert r.returncode == 1 and "keyconnect-api" in r.stderr


@pytest.mark.parametrize("external", ["postgres"])
def test_external_service_setup_is_refused_with_a_reason(tmp_path, external):
    """Postgres outside the setup (external-postgres): the restore goes to your Postgres; refuse, naming it."""
    d = tmp_path / "modules"
    d.mkdir()
    module(d, "keyconnect-api", {"keyconnect-api": {"image": "api:1"}})
    r = subprocess.run(
        [sys.executable, str(SCRIPT), str(d), str(tmp_path / "o.yaml")], capture_output=True, text=True, check=False
    )
    assert r.returncode == 1 and external in r.stderr


def test_bind_mounts_are_read_only_in_the_throwaway_copy(tmp_path):
    """Security review L6: a kept service's host bind mount (an operator overlay with production data) is mounted
    read-only in the throwaway copy; named volumes stay writable (the throwaway project's own)."""
    bind = {"type": "bind", "source": "/srv/prod-config", "target": "/etc/keyconnect"}
    stack = build(tmp_path, **{"zz-overlay": {"keyconnect-api": {"image": "api:1", "volumes": [bind]}}})
    api = stack["services"]["keyconnect-api"]["volumes"]
    assert api == [{"type": "bind", "source": "/srv/prod-config", "target": "/etc/keyconnect", "read_only": True}]
    assert not stack["services"]["postgres"]["volumes"][0].get("read_only")
