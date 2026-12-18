"""9.1 (spec deployment-modules "Migrate an existing deployment", design D11): `migrate <old .env> <dir>` writes
a single-host setup that reproduces the 0.x stack: same compose project (so the same volumes), public URL from
the old variables, backups and config where they were, secrets only in the new .env."""

import pathlib
import tomllib

import pytest

from kcdeploy import cli, resolve

SECRETS = {
    "LITELLM_MASTER_KEY": "sk-old-master",
    "PG_PASSWORD_ROOT": "pw-root",
    "PG_PASSWORD_LITELLM": "pw-litellm",
    "PG_PASSWORD_KEYCONNECT": "pw-keyconnect",
    "PG_PASSWORD_KEYCLOAK": "pw-keycloak",
    "PG_PASSWORD_LITELLM_SPEND_RO": "pw-spend",
    "KC_BOOTSTRAP_ADMIN_PASSWORD": "pw-bootstrap",
    "KEYCLOAK_WEB_CLIENT_SECRET": "s-web",
    "KEYCLOAK_GATE_CLIENT_SECRET": "s-gate",
    "KEYCLOAK_SYNC_CLIENT_SECRET": "s-sync",
    "KEYCLOAK_LITELLM_CLIENT_SECRET": "s-litellm",
    "KEYCLOAK_SESSIONS_CLIENT_SECRET": "s-sessions",
    "KEYCONNECT_EVENTS_HMAC_SECRET": "s-hmac",
    "KEYCONNECT_SESSION_SECRET": "s-session",
    "KEYCONNECT_DOWNLOAD_URL_SECRET": "s-download",
    "KEYCONNECT_ENCRYPTION_KEY": "k1:abc",
}


def old_install(tmp_path: pathlib.Path, extra: str = "", replicas: bool = False) -> pathlib.Path:
    ops = tmp_path / "keyconnect-0.8.0"
    ops.mkdir()
    lines = [
        "COMPOSE_FILE=compose.yaml:compose.prod.yaml",
        "KEYCONNECT_VERSION=0.8.0",
        "KEYCONNECT_DOMAIN=kc.example.org",
        "BACKUP_AGE_RECIPIENT=age1pub",
        "KEYCLOAK_SMTP_HOST=smtp.example.org",  # required since keyconnect-owns-membership (sign-up verification)
        "KEYCLOAK_SMTP_FROM=keyconnect@example.org",
        *(f"{k}={v}" for k, v in SECRETS.items()),
    ]
    (ops / ".env").write_text("\n".join(lines) + "\n" + extra)
    if replicas:
        (ops / "compose.replicas.yaml").write_text(
            "services:\n  litellm-2:\n    extends: { file: compose.yaml, service: litellm }\n"
            "  litellm-3:\n    extends: { file: compose.yaml, service: litellm }\n"
        )
    return ops / ".env"


def settings_of(target: pathlib.Path) -> dict:
    return tomllib.loads((target / "single-host/setup.toml").read_text())["settings"]


def test_production_env_becomes_a_single_host_setup(tmp_path, capsys):
    env = old_install(tmp_path)
    target = tmp_path / "setup"
    assert cli.main(["migrate", str(env), str(target)]) == 0
    s = settings_of(target)
    assert s["KEYCONNECT_PUBLIC_URL"] == "https://kc.example.org"
    assert s["KEYCONNECT_COMPOSE_PROJECT"] == "keyconnect"  # same volumes: keyconnect_pgdata, ...
    assert s["KEYCONNECT_VERSION"] == "0.8.0"
    assert s["KEYCONNECT_BACKUP_PATH"] == "/var/backups/keyconnect"  # the production default before
    assert s["KEYCONNECT_CONFIG_DIR"] == str(env.parent / "config")
    assert s["KEYCLOAK_SMTP_HOST"] == "smtp.example.org"
    new_env = resolve.read_env_file(target / "single-host/.env")
    assert all(new_env[k] == v for k, v in SECRETS.items()) and new_env["BACKUP_AGE_RECIPIENT"] == "age1pub"
    # LiteLLM's stored models were encrypted with the master key: the salt key keeps that value
    assert new_env["LITELLM_SALT_KEY"] == SECRETS["LITELLM_MASTER_KEY"]
    toml = (target / "single-host/setup.toml").read_text()
    assert not any(v in toml for v in SECRETS.values())
    assert (target / "_shared/modules/postgres/module.toml").exists()
    assert not (target / "_shared/modules/postgres/init-databases.sh").is_symlink()  # a real copy
    plan = resolve.plan(target / "single-host/setup.toml")
    assert [r.module.name for r in plan.modules][-2:] == ["edge-caddy", "backup"]
    out = capsys.readouterr().out
    assert "deploy.sh plan" in out and "deploy.sh upgrade" in out


def test_old_variables_are_translated(tmp_path):
    extra = (
        "KEYCONNECT_HTTPS_PORT=8443\nKEYCONNECT_TLS_LOCAL_CERTS=local_certs\nBACKUP_PATH=/srv/kc-backups\n"
        "KEYCONNECT_CONFIG_DIR=/etc/kc\nKEYCONNECT_TRUSTED_PROXIES=10.0.0.0/24\nCOMPOSE_PROJECT_NAME=kc-prod\n"
        "KEYCONNECT_REGISTRY=registry.corp/kc\nKEYCONNECT_ENCRYPTION_KEYS_OLD=k0:old\n"
    )
    target = tmp_path / "setup"
    assert cli.main(["migrate", str(old_install(tmp_path, extra)), str(target)]) == 0
    s = settings_of(target)
    assert s["KEYCONNECT_PUBLIC_URL"] == "https://kc.example.org:8443"
    assert s["KEYCONNECT_TLS"] == "internal"
    assert s["KEYCONNECT_BACKUP_PATH"] == "/srv/kc-backups" and s["KEYCONNECT_CONFIG_DIR"] == "/etc/kc"
    assert s["KEYCONNECT_TRUSTED_PROXIES"] == "10.0.0.0/24" and s["KEYCONNECT_COMPOSE_PROJECT"] == "kc-prod"
    assert s["KEYCONNECT_REGISTRY"] == "registry.corp/kc"
    assert not any(
        k in s for k in ("KEYCONNECT_HTTPS_PORT", "KEYCONNECT_TLS_LOCAL_CERTS", "BACKUP_PATH", "KEYCONNECT_DOMAIN")
    )
    assert resolve.read_env_file(target / "single-host/.env")["KEYCONNECT_ENCRYPTION_KEYS_OLD"] == "k0:old"


def test_replicas_file_becomes_replica_modules(tmp_path):
    target = tmp_path / "setup"
    assert cli.main(["migrate", str(old_install(tmp_path, replicas=True)), str(target)]) == 0
    s = settings_of(target)
    assert s["KEYCONNECT_LITELLM_UPSTREAMS"] == "http://litellm:4000 http://litellm-2:4000 http://litellm-3:4000"
    plan = resolve.plan(target / "single-host/setup.toml")
    names = [r.module.name for r in plan.modules]
    assert {"litellm-2", "litellm-3"} <= set(names) and names.index("litellm-3") < names.index("edge-caddy")


def test_dev_env_with_an_http_port(tmp_path):
    env = old_install(tmp_path)
    env.write_text(
        env.read_text().replace("COMPOSE_FILE=compose.yaml:compose.prod.yaml\n", "KEYCONNECT_HTTP_PORT=8480\n")
    )
    target = tmp_path / "setup"
    assert cli.main(["migrate", str(env), str(target)]) == 0
    s = settings_of(target)
    assert s["KEYCONNECT_PUBLIC_URL"] == "http://kc.example.org:8480"
    assert s["KEYCONNECT_EDGE_BIND_HTTP"] == "127.0.0.1:8480" and s["KEYCONNECT_EDGE_BIND_HTTPS"] == ""


@pytest.mark.parametrize("existing", ["single-host/setup.toml", "setup.toml"])
def test_refuses_a_target_that_holds_a_setup(tmp_path, capsys, existing):
    target = tmp_path / "setup"
    (target / existing).parent.mkdir(parents=True)
    (target / existing).write_text("[setup]\n")
    before = sorted(p.relative_to(target) for p in target.rglob("*"))
    assert cli.main(["migrate", str(old_install(tmp_path)), str(target)]) == 1
    assert "already" in capsys.readouterr().err
    assert sorted(p.relative_to(target) for p in target.rglob("*")) == before


def test_usage_needs_both_paths(capsys):
    assert cli.main(["migrate", "/nonexistent/.env"]) == 2
    assert "migrate <.env> <target dir>" in capsys.readouterr().err


def test_from_a_bundle_the_bundle_release_wins_over_the_old_version(tmp_path, monkeypatch):
    """In a release bundle, release.env (next to deploy.sh) names this release: migrate writes its version,
    registry and signing identity, so `upgrade` deploys the new release, not the old .env's."""
    from kcdeploy import migrate

    release = tmp_path / "release.env"
    release.write_text(
        "KEYCONNECT_VERSION='0.9.0'\nKEYCONNECT_REGISTRY='ghcr.io/acme'\nKEYCONNECT_COSIGN_IDENTITY='^id$'\n"
    )
    monkeypatch.setattr(migrate, "RELEASE_ENV", release)
    target = tmp_path / "setup"
    assert cli.main(["migrate", str(old_install(tmp_path)), str(target)]) == 0
    s = settings_of(target)
    assert s["KEYCONNECT_VERSION"] == "0.9.0" and s["KEYCONNECT_REGISTRY"] == "ghcr.io/acme"
    assert s["KEYCONNECT_COSIGN_IDENTITY"] == "^id$"


def test_project_name_from_the_old_compose_files(tmp_path):
    """The old stack's project is the `name:` of its compose files (0.x compose.yaml: `name: keyconnect`; a later
    file in COMPOSE_FILE wins), unless COMPOSE_PROJECT_NAME is set: the setup must reuse exactly those volumes."""
    env = old_install(tmp_path)
    (env.parent / "compose.yaml").write_text("name: keyconnect\nservices: {}\n")
    (env.parent / "compose.local.yaml").write_text("# a local override\nname: kcmig\n")
    env.write_text(
        env.read_text().replace(
            "COMPOSE_FILE=compose.yaml:compose.prod.yaml",
            "COMPOSE_FILE=compose.yaml:compose.prod.yaml:compose.local.yaml",
        )
    )
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    assert settings_of(tmp_path / "new")["KEYCONNECT_COMPOSE_PROJECT"] == "kcmig"


def test_internal_ca_install_verifies_against_its_own_ca(tmp_path):
    """An old install on Caddy's internal CA (KEYCONNECT_TLS_LOCAL_CERTS, a port) migrates like the staging example:
    `verify` trusts the edge's CA (root.crt, copied out on up) and connects to the loopback port."""
    env = old_install(tmp_path, extra="KEYCONNECT_TLS_LOCAL_CERTS=local_certs\nKEYCONNECT_HTTPS_PORT=18943\n")
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    s = settings_of(tmp_path / "new")
    assert s["KEYCONNECT_TLS"] == "internal" and s["KEYCONNECT_VERIFY_CA"] == "root.crt"
    assert s["KEYCONNECT_VERIFY_CONNECT"] == "127.0.0.1:18943" and s["KEYCONNECT_EDGE_BIND_HTTPS"] == "127.0.0.1:18943"


def test_replicas_file_other_content_is_reported_not_turned_into_replicas(tmp_path, capsys):
    """Only services that extend `litellm` are replicas; any other service or top-level key in compose.replicas.yaml
    (an operator's own override) is named in a warning so it is carried over by hand."""
    env = old_install(tmp_path)
    (env.parent / "compose.replicas.yaml").write_text(
        "services:\n  litellm-2:\n    extends: { file: compose.yaml, service: litellm }\n"
        "  postgres:\n    shm_size: 1g\n"
        "volumes:\n  extra:\n"
    )
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    mods = tomllib.loads((tmp_path / "new/single-host/setup.toml").read_text())["setup"]["modules"]
    assert any(m.endswith("/litellm-2") for m in mods) and not any(m.endswith(("/postgres-2", "/extra")) for m in mods)
    err = capsys.readouterr().err
    assert "postgres" in err and "not carried over" in err


def test_old_signing_settings_do_not_override_the_new_release(tmp_path):
    """install.sh wrote KEYCONNECT_COSIGN_IDENTITY into the old .env; the migrated .env must not keep it (it would
    override the setup's identity of the new release). A COSIGN_KEY path moves to setup.toml, absolute."""
    env = old_install(tmp_path, extra="KEYCONNECT_COSIGN_IDENTITY=^old$\nKEYCONNECT_COSIGN_KEY=keys/mirror.pub\n")
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    new_env = (tmp_path / "new/single-host/.env").read_text()
    assert "KEYCONNECT_COSIGN_IDENTITY" not in new_env and "KEYCONNECT_COSIGN_KEY" not in new_env
    s = settings_of(tmp_path / "new")
    assert s["KEYCONNECT_COSIGN_KEY"] == str((env.parent / "keys/mirror.pub").resolve())
    assert s.get("KEYCONNECT_COSIGN_IDENTITY") != "^old$"


def test_internal_ca_without_port_80_gets_the_litellm_forwarded_proto_overlay(tmp_path):
    """No port 80 (old local staging): LiteLLM's SSO trailing-slash redirect needs FORWARDED_ALLOW_IPS, as the
    staging example sets through its overlay; migrate carries it over."""
    env = old_install(tmp_path, extra="KEYCONNECT_TLS_LOCAL_CERTS=local_certs\nKEYCONNECT_HTTPS_PORT=18943\n")
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    s = settings_of(tmp_path / "new")
    overlay = tmp_path / "new/single-host" / s["KEYCONNECT_COMPOSE_OVERLAYS"] / "litellm.yaml"
    assert "FORWARDED_ALLOW_IPS" in overlay.read_text()


def test_migrated_env_is_private_and_keeps_every_secret_exactly(tmp_path):
    """Security review L2: the new .env is created 0600 (never briefly readable) and each value is quoted, so a
    secret with ` #`, quotes or spaces reads back unchanged under the Compose comment rule."""
    import stat

    tricky = {"PW_A": "abc #def", "PW_B": "it's", "PW_C": 'say "hi"', "PW_D": " lead"}
    env = old_install(
        tmp_path, extra="".join(f"{k}='{v}'\n" if "'" not in v else f'{k}="{v}"\n' for k, v in tricky.items())
    )
    assert cli.main(["migrate", str(env), str(tmp_path / "new")]) == 0
    new_env = tmp_path / "new/single-host/.env"
    assert stat.S_IMODE(new_env.stat().st_mode) == 0o600
    back = resolve.read_env_file(new_env)
    assert {k: back[k] for k in tricky} == tricky
