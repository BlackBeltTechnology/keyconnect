"""10.6: offline installs. KEYCONNECT_OFFLINE_IMAGES=<tarball> (relative to the setup): `check` and `up` verify it
against SHA256SUMS next to it; `up`/`upgrade` load it (`docker load`) before any module starts and the modules pull
nothing (KEYCONNECT_OFFLINE=1). Without SHA256SUMS listing it, nothing is loaded."""

import hashlib

import pytest
from deploytest import module_toml

from kcdeploy import lifecycle, resolve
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
