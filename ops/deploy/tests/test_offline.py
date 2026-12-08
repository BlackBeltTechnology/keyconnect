"""10.6: offline installs. KEYCONNECT_OFFLINE_IMAGES=<tarball> (relative to the setup): `check` and `up` verify it
against SHA256SUMS next to it; `up`/`upgrade` load it (`docker load`) before any module starts and the modules pull
nothing (KEYCONNECT_OFFLINE=1). Without SHA256SUMS listing it, nothing is loaded."""

import hashlib

import pytest
from deploytest import module_toml

from kcdeploy import cli, lifecycle, resolve
from kcdeploy.errors import DeployError


@pytest.fixture
def offline(tmp_path, make_setup, monkeypatch):
    images = tmp_path / "keyconnect-server-images-1.0.0-amd64.tar.gz"
    images.write_bytes(b"image set")
    loaded: list[str] = []
    monkeypatch.setattr(lifecycle, "_docker_load", lambda path: loaded.append(str(path)))
    p = make_setup({"a": module_toml("a", {"a.x": "1"})}, settings={"KEYCONNECT_OFFLINE_IMAGES": images.name})
    return p, images, loaded


def sums(images, digest=None):
    d = digest or hashlib.sha256(images.read_bytes()).hexdigest()
    (images.parent / "SHA256SUMS").write_text(f"{d}  {images.name}\n")


def test_matching_set_is_loaded_before_modules_and_pull_is_off(offline):
    p, images, loaded = offline
    sums(images)
    plan = resolve.plan(p)
    lifecycle.load_offline_images(plan)
    assert loaded == [str(images)]
    assert plan.settings["KEYCONNECT_OFFLINE"] == "1"


def test_mismatch_changes_nothing(offline):
    p, images, loaded = offline
    sums(images, "0" * 64)
    with pytest.raises(DeployError, match="does not match SHA256SUMS"):
        lifecycle.load_offline_images(resolve.plan(p))
    assert loaded == []


def test_unlisted_or_missing_sums_refused(offline):
    p, images, loaded = offline
    with pytest.raises(DeployError, match="SHA256SUMS"):
        lifecycle.load_offline_images(resolve.plan(p))
    (images.parent / "SHA256SUMS").write_text(f"{'0' * 64}  other.tar.gz\n")
    with pytest.raises(DeployError, match="not listed"):
        lifecycle.load_offline_images(resolve.plan(p))
    assert loaded == []


def test_missing_set_names_the_setting(offline):
    p, images, _ = offline
    images.unlink()
    with pytest.raises(DeployError, match="KEYCONNECT_OFFLINE_IMAGES"):
        lifecycle.load_offline_images(resolve.plan(p))


def test_no_setting_no_load(tmp_path, make_setup, monkeypatch):
    loaded: list[str] = []
    monkeypatch.setattr(lifecycle, "_docker_load", lambda path: loaded.append(str(path)))
    plan = resolve.plan(make_setup({"a": module_toml("a", {"a.x": "1"})}))
    lifecycle.load_offline_images(plan)
    assert loaded == [] and "KEYCONNECT_OFFLINE" not in plan.settings


def test_offline_install_verifies_the_set_not_registry_signatures(tmp_path, make_setup, monkeypatch):
    """Offline (KEYCONNECT_OFFLINE_IMAGES): no registry to ask, so cosign is skipped; the set's SHA256SUMS (from the
    GPG-signed release) is the check, as install.sh did."""
    images = tmp_path / "set.tar.gz"
    images.write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(f"{hashlib.sha256(b'x').hexdigest()}  set.tar.gz\n")
    toml = module_toml("a", {"a.x": "1"}).replace("[module]\n", '[module]\nsigned_images = ["reg/keyconnect-api:1"]\n')
    p = make_setup({"a": toml}, settings={"KEYCONNECT_OFFLINE_IMAGES": "set.tar.gz"})
    called: list[str] = []
    monkeypatch.setattr(lifecycle, "_docker_load", lambda path: None)
    monkeypatch.setattr(
        lifecycle.subprocess,
        "run",
        lambda argv, **kw: called.append(argv[0]) or (_ for _ in ()).throw(AssertionError(argv)),
    )
    plan = resolve.plan(p)
    lifecycle.load_offline_images(plan)
    lifecycle.verify_signatures(plan)
    assert called == []


def test_offline_upgrade_checks_the_set_and_asks_no_registry(tmp_path, make_setup, monkeypatch):
    """`upgrade` offline: the set is checked against SHA256SUMS before anything, no cosign call (no registry), the
    backup still runs before the new images start, and the set is loaded once."""
    images = tmp_path / "set.tar.gz"
    images.write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(f"{hashlib.sha256(b'x').hexdigest()}  set.tar.gz\n")
    toml = module_toml("a", {"a.x": "1"}).replace("[module]\n", '[module]\nsigned_images = ["reg/keyconnect-api:1"]\n')
    p = make_setup({"a": toml}, settings={"KEYCONNECT_OFFLINE_IMAGES": "set.tar.gz"})
    order: list[str] = []
    monkeypatch.setattr(lifecycle, "_docker_load", lambda path: order.append("load"))
    monkeypatch.setattr(lifecycle, "_cosign", lambda plan: (_ for _ in ()).throw(AssertionError("cosign offline")))
    monkeypatch.setattr(lifecycle, "backup", lambda plan: order.append("backup") or 1)
    monkeypatch.setattr(lifecycle, "start", lambda plan, *a, **k: order.append("start"))
    monkeypatch.setattr(lifecycle, "preflight", lambda plan: order.append("preflight"))
    monkeypatch.setattr(lifecycle, "wait_healthy", lambda *a, **k: None, raising=False)
    plan = resolve.plan(p)
    try:
        lifecycle.upgrade(plan, verify=lambda plan: None, interval=0, allow_no_backup=True)
    except Exception as e:  # anything after start (health, verify) is not this test's subject
        if "cosign" in str(e):
            raise
    assert order[:1] == ["load"] or order.index("load") < order.index("backup"), order
    assert order.count("load") == 1 and order.index("backup") < order.index("start"), order


def test_offline_upgrade_with_a_damaged_set_changes_nothing(tmp_path, make_setup, monkeypatch):
    images = tmp_path / "set.tar.gz"
    images.write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  set.tar.gz\n")
    p = make_setup({"a": module_toml("a", {"a.x": "1"})}, settings={"KEYCONNECT_OFFLINE_IMAGES": "set.tar.gz"})
    calls: list[str] = []
    monkeypatch.setattr(lifecycle, "backup", lambda plan: calls.append("backup") or 1)
    with pytest.raises(DeployError, match="does not match SHA256SUMS"):
        lifecycle.upgrade(resolve.plan(p), verify=lambda plan: None, interval=0, allow_no_backup=True)
    assert calls == []


def test_check_verifies_the_offline_set(tmp_path, make_setup):
    """docs/deploy.md: `check` verifies the set (exists, listed in SHA256SUMS, hash) without loading it."""
    images = tmp_path / "set.tar.gz"
    images.write_bytes(b"x")
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  set.tar.gz\n")
    p = make_setup({"a": module_toml("a", {"a.x": "1"})}, settings={"KEYCONNECT_OFFLINE_IMAGES": "set.tar.gz"})
    with pytest.raises(DeployError, match="does not match SHA256SUMS"):
        cli.preflight(resolve.plan(p))


@pytest.mark.parametrize(
    "name",
    ["KEYCONNECT_OFFLINE_IMAGES", "KEYCONNECT_COSIGN_KEY", "KEYCONNECT_COSIGN_IDENTITY", "KEYCONNECT_VERIFY_CA",
     "KEYCONNECT_VERIFY_CONNECT"],
)  # fmt: skip
def test_engine_settings_come_from_the_environment_too(make_setup, monkeypatch, name):
    """Settings only the engine reads (no module declares them) override from the environment like module settings
    (the release smoke exports KEYCONNECT_OFFLINE_IMAGES; it was ignored)."""
    p = make_setup({"a": module_toml("a", {"a.x": "1"})})
    monkeypatch.setenv(name, "from-env")
    assert resolve.plan(p).settings.get(name) == "from-env"


def test_every_setting_the_engine_reads_is_an_engine_setting():
    """A setting read by kcdeploy itself (not only by modules) must be in ENGINE_SETTINGS, or the environment cannot
    set it when no module declares it."""
    import pathlib
    import re

    src = pathlib.Path(resolve.__file__).parent
    read = set()
    for f in src.rglob("*.py"):
        if f.name == "migrate.py":  # writes settings for the new setup, reads none
            continue
        read |= set(re.findall(r'(?:settings|\bs)(?:\.get\(|\[)"(KEYCONNECT_[A-Z_]+)"', f.read_text()))
    derived = {"KEYCONNECT_OFFLINE", "KEYCONNECT_INSTALLERS_IMAGE"}  # set by the engine itself
    declared_by_modules = {"KEYCONNECT_VERSION", "KEYCONNECT_REGISTRY", "KEYCONNECT_TLS", "KEYCONNECT_INSTALLERS",
                           "KEYCONNECT_BACKUP_PATH", "KEYCONNECT_CONFIG_DIR", "KEYCONNECT_LITELLM_UPSTREAMS",
                           "KEYCONNECT_KC_ADMIN_HOST", "KEYCONNECT_LITELLM_ADMIN_HOST"}  # fmt: skip
    assert read - derived - declared_by_modules - resolve.ENGINE_SETTINGS == set()
