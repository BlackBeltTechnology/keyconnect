"""3.3-3.5: setup loading, slot resolution and order, settings layering, old variables, consistency checks."""

import pytest
from deploytest import module_toml

from kcdeploy import resolve
from kcdeploy.errors import DeployError


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("KEYCONNECT_SCHEME", "KEYCONNECT_HTTPS_PORT", "KEYCONNECT_TLS_LOCAL_CERTS", "KEYCONNECT_PUBLIC_URL"):
        monkeypatch.delenv(k, raising=False)


# ---- 3.3 setup loading


def test_missing_setup_file(tmp_path):
    with pytest.raises(DeployError, match="no setup file"):
        resolve.plan(tmp_path / "setup.toml")


def test_setup_lists_modules_relative_to_itself(make_setup):
    p = make_setup({"a": module_toml("a")})
    plan = resolve.plan(p)
    assert [m.module.name for m in plan.modules] == ["a"]


def test_setup_unknown_field(make_setup):
    p = make_setup({"a": module_toml("a")})
    p.write_text(p.read_text() + "\n[oops]\nx = 1\n")
    with pytest.raises(DeployError, match="'oops'"):
        resolve.plan(p)


def test_setup_without_modules(tmp_path):
    (tmp_path / "setup.toml").write_text('[setup]\nname = "x"\nmodules = []\n')
    with pytest.raises(DeployError, match="no modules"):
        resolve.plan(tmp_path / "setup.toml")


# ---- 3.4 slots


def test_provider_templates_and_order(make_setup):
    p = make_setup(
        {
            "api": module_toml(
                "api",
                {"api.url": "http://api:${API_PORT}"},
                requires=("db.url",),
                extra='[settings.API_PORT]\ndefault = "8000"\n',
            ),
            "edge": module_toml("edge", {"route-contract": "edge"}, requires=("api.url",)),
            "db": module_toml(
                "db",
                {"db.url": "postgresql://kc:${PG_PASSWORD}@db:5432/kc"},
                extra="[settings.PG_PASSWORD]\nrequired = true\nsecret = true\n",
            ),
        },
        env="PG_PASSWORD=s3cret-value\n",
    )
    plan = resolve.plan(p)
    assert [m.module.name for m in plan.modules] == ["db", "api", "edge"]
    assert plan.slots["api.url"].value == "http://api:8000"
    assert plan.slots["db.url"].provider == "db"
    assert "s3cret-value" not in plan.mask(plan.slots["db.url"].value)
    assert [m.module.name for m in reversed(plan.modules)] == ["edge", "api", "db"]  # down order


def test_setup_fills_a_slot_directly(make_setup):
    p = make_setup(
        {"api": module_toml("api", requires=("db.url",))}, slots={"db.url": "postgresql://kc@db.corp.internal/kc"}
    )
    plan = resolve.plan(p)
    assert plan.slots["db.url"].value == "postgresql://kc@db.corp.internal/kc"
    assert plan.slots["db.url"].provider == "setup.toml"


def test_unfilled_slot_names_slot_and_module(make_setup):
    p = make_setup({"edge": module_toml("edge", {"route-contract": "x"}, requires=("api.url",))})
    with pytest.raises(DeployError, match=r"api\.url.*edge"):
        resolve.plan(p)


def test_slot_used_in_a_template_is_required(make_setup):
    p = make_setup({"edge": module_toml("edge", {"route-contract": "${slot:api.url}"})})
    with pytest.raises(DeployError, match=r"api\.url.*edge"):
        resolve.plan(p)


def test_slot_provided_twice_names_both(make_setup):
    p = make_setup({"pg1": module_toml("pg1", {"db.url": "a"}), "pg2": module_toml("pg2", {"db.url": "b"})})
    with pytest.raises(DeployError, match=r"db\.url.*pg1.*pg2"):
        resolve.plan(p)


def test_setup_slot_and_module_both_provide(make_setup):
    p = make_setup({"pg": module_toml("pg", {"db.url": "a"})}, slots={"db.url": "b"})
    with pytest.raises(DeployError, match=r"db\.url.*setup\.toml.*pg"):
        resolve.plan(p)


def test_cycle_names_the_modules(make_setup):
    p = make_setup(
        {"a": module_toml("a", {"a.x": "1"}, requires=("b.x",)), "b": module_toml("b", {"b.x": "1"}, requires=("a.x",))}
    )
    with pytest.raises(DeployError, match=r"cycle.*a.*b"):
        resolve.plan(p)


def test_late_reference_fills_the_value_without_ordering(make_setup):
    """`${late:slot}`: an address a module calls only after it started (no start-order edge, so mutual
    references such as api <-> litellm are no cycle)."""
    p = make_setup(
        {
            "api": module_toml("api", {"api.url": "http://api"}, extra='[env]\nLITELLM = "${late:llm.url}"\n'),
            "llm": module_toml("llm", {"llm.url": "http://llm"}, extra='[env]\nMAP = "${slot:api.url}"\n'),
        }
    )
    plan = resolve.plan(p)
    assert [r.module.name for r in plan.modules] == ["api", "llm"]
    env = {r.module.name: r.env for r in plan.modules}
    assert env["api"]["LITELLM"] == "http://llm" and env["llm"]["MAP"] == "http://api"


def test_late_reference_to_an_unfilled_slot_fails(make_setup):
    p = make_setup({"a": module_toml("a", extra='[env]\nX = "${late:nobody.url}"\n')})
    with pytest.raises(DeployError, match=r"nobody\.url.*a"):
        resolve.plan(p)


def test_publish_rendering_empty_is_not_published(make_setup):
    settings = '[settings.BIND_HTTPS]\ndefault = ""\n[settings.BIND_HTTP]\ndefault = "127.0.0.1:8490"\n'
    toml = module_toml("edge", extra=settings).replace(
        "[provides]", 'publishes = ["${BIND_HTTP}", "${BIND_HTTPS}"]\n\n[provides]'
    )
    plan = resolve.plan(make_setup({"edge": toml}))
    assert plan.modules[0].publishes == ("127.0.0.1:8490",)


def test_unknown_setting_in_a_template(make_setup):
    p = make_setup({"a": module_toml("a", {"a.x": "${NOPE}"})})
    with pytest.raises(DeployError, match=r"NOPE.*a"):
        resolve.plan(p)


# ---- 3.5 settings


def test_layering_setup_then_env_file_then_process(make_setup, monkeypatch):
    extra = '[settings.A]\ndefault = "module"\n[settings.B]\ndefault = "module"\n[settings.C]\ndefault = "module"\n'
    p = make_setup(
        {"m": module_toml("m", extra=extra)}, settings={"A": "setup", "B": "setup"}, env="B=envfile\nC=envfile\n"
    )
    monkeypatch.setenv("C", "process")
    s = resolve.plan(p).settings
    assert (s["A"], s["B"], s["C"]) == ("setup", "envfile", "process")


def test_process_env_set_to_empty_overrides_a_default(make_setup, monkeypatch):
    """`KEYCONNECT_EDGE_BIND_HTTP=` (set, empty) means "not published", not "use the default 0.0.0.0:80"."""
    extra = '[settings.BIND]\ndefault = "0.0.0.0:80"\n'
    p = make_setup({"m": module_toml("m", extra=extra)})
    monkeypatch.setenv("BIND", "")
    assert resolve.plan(p).settings["BIND"] == ""


def test_required_setting_missing(make_setup):
    p = make_setup({"m": module_toml("m", extra="[settings.PG_PASSWORD]\nrequired = true\n")})
    with pytest.raises(DeployError, match=r"PG_PASSWORD.*m"):
        resolve.plan(p)


def test_empty_setting_with_warn_empty_is_a_warning(make_setup, monkeypatch):
    """keyconnect-owns-membership 2.2: a setting may warn when left empty (first admin email) without failing."""
    extra = '[settings.FIRST]\ndefault = ""\nwarn_empty = "nobody becomes the first admin"\n'
    p = make_setup({"m": module_toml("m", extra=extra)})
    assert "FIRST is not set: nobody becomes the first admin" in resolve.plan(p).warnings
    monkeypatch.setenv("FIRST", "alice@example.com")
    assert not [w for w in resolve.plan(p).warnings if "FIRST" in w]


def test_conflicting_module_defaults(make_setup):
    p = make_setup(
        {
            "a": module_toml("a", extra='[settings.PORT]\ndefault = "1"\n'),
            "b": module_toml("b", extra='[settings.PORT]\ndefault = "2"\n'),
        }
    )
    with pytest.raises(DeployError, match=r"PORT.*a.*b"):
        resolve.plan(p)


@pytest.mark.parametrize("value", ["0.0.0.0/0", "10.0.0.0/8,::/0"])
def test_trust_everyone_refused(make_setup, value):
    p = make_setup({"m": module_toml("m")}, settings={"KEYCONNECT_TRUSTED_PROXIES": value})
    with pytest.raises(DeployError, match="KEYCONNECT_TRUSTED_PROXIES"):
        resolve.plan(p)


def test_tls_off_with_https_listener(make_setup):
    p = make_setup({"m": module_toml("m")}, settings={"KEYCONNECT_TLS": "off", "KEYCONNECT_EDGE_SCHEME": "https"})
    with pytest.raises(DeployError, match=r"KEYCONNECT_TLS.*KEYCONNECT_EDGE_SCHEME"):
        resolve.plan(p)


def test_old_https_port_maps_to_public_url_with_warning(make_setup):
    p = make_setup(
        {"m": module_toml("m")}, settings={"KEYCONNECT_DOMAIN": "kc.localhost"}, env="KEYCONNECT_HTTPS_PORT=8443\n"
    )
    plan = resolve.plan(p)
    assert plan.settings["KEYCONNECT_PUBLIC_URL"] == "https://kc.localhost:8443"
    assert any("KEYCONNECT_HTTPS_PORT" in w and "KEYCONNECT_PUBLIC_URL" in w for w in plan.warnings)


def test_old_scheme_http_maps(make_setup):
    p = make_setup({"m": module_toml("m")}, settings={"KEYCONNECT_DOMAIN": "kc.test", "KEYCONNECT_SCHEME": "http"})
    assert resolve.plan(p).settings["KEYCONNECT_PUBLIC_URL"] == "http://kc.test"


def test_old_local_certs_maps_to_tls_internal(make_setup):
    p = make_setup({"m": module_toml("m")}, settings={"KEYCONNECT_TLS_LOCAL_CERTS": "local_certs"})
    plan = resolve.plan(p)
    assert plan.settings["KEYCONNECT_TLS"] == "internal"
    assert any("KEYCONNECT_TLS_LOCAL_CERTS" in w for w in plan.warnings)


def test_old_and_new_both_set(make_setup):
    p = make_setup(
        {"m": module_toml("m")}, settings={"KEYCONNECT_SCHEME": "https", "KEYCONNECT_PUBLIC_URL": "https://a"}
    )
    with pytest.raises(DeployError, match=r"KEYCONNECT_SCHEME.*KEYCONNECT_PUBLIC_URL"):
        resolve.plan(p)


def test_every_env_file_value_is_masked_even_undeclared(make_setup):
    """Secrets live in the env file: a password used only in a [slots] URL (external Postgres, no module declares
    it) is masked like a declared secret."""
    p = make_setup(
        {"api": module_toml("api", requires=("db.url",))},
        slots={"db.url": "postgresql://kc:${PG_PASSWORD_KEYCONNECT}@db.corp.internal/keyconnect"},
        env="PG_PASSWORD_KEYCONNECT=s3cr3t-value\nKEYCONNECT_DOMAIN=localhost\n",
    )
    plan = resolve.plan(p)
    assert plan.mask("http://localhost:8480") == "http://localhost:8480"  # not a secret by its name
    assert plan.slots["db.url"].value.endswith("s3cr3t-value@db.corp.internal/keyconnect")
    assert "s3cr3t-value" not in plan.mask(plan.slots["db.url"].value)


def test_installers_image_is_derived_and_off_for_none(tmp_path):
    """KEYCONNECT_INSTALLERS_IMAGE: the installers image that runs (checked); empty for KEYCONNECT_INSTALLERS=none."""
    import pathlib
    import shutil

    from kcdeploy import resolve as r

    root = pathlib.Path(__file__).resolve().parents[3] / "docs/deploy/examples"
    shutil.copytree(root / "single-host", tmp_path / "single-host")
    shutil.copytree(root / "_shared", tmp_path / "_shared")
    setup = tmp_path / "single-host" / "setup.toml"
    env = (tmp_path / "single-host" / ".env.example").read_text()
    (tmp_path / "single-host" / ".env").write_text(env.replace("CHANGE-ME", "x"))
    signed = lambda p: {i for m in p.modules for i in m.signed_images}  # noqa: E731
    version = r.plan(setup).settings["KEYCONNECT_VERSION"]
    assert f"ghcr.io/blackbelttechnology/keyconnect-installers:{version}" in signed(r.plan(setup))
    setup.write_text(setup.read_text().replace("[settings]\n", '[settings]\nKEYCONNECT_INSTALLERS = "none"\n', 1))
    assert not any("installers" in i for i in signed(r.plan(setup)))


def test_env_file_inline_comments_as_compose_reads_them(tmp_path):
    """Unquoted `KEY=value   # note`: the value ends before ` #` (Docker Compose's .env rule); a `#` without a space
    before it and anything inside quotes stays part of the value."""
    f = tmp_path / ".env"
    f.write_text("A=age1abc   # age public key\nB=postgresql://h/db#frag\nC='x # y'\nD=\"v # w\"  # note\nE=\n")
    v = resolve.read_env_file(f)
    assert v == {"A": "age1abc", "B": "postgresql://h/db#frag", "C": "x # y", "D": "v # w", "E": ""}


@pytest.mark.parametrize(
    "value",
    ["10.0.0.0/8 0.0.0.0/0", "0.0.0.0/1,128.0.0.0/1", "::/1,8000::/1", "10.0.0.0/8;evil", "private_ranges", "0/0",
     "10.0.0.0/7"],
)  # fmt: skip
def test_trusted_proxies_refuses_every_form_of_trusting_everyone(make_setup, monkeypatch, value):
    """Security review M4: split on commas and whitespace (what the edges read), only networks or hostnames, no
    prefix shorter than /8 (IPv4) or /16 (IPv6), so no list can trust every address."""
    p = make_setup({"m": module_toml("m", extra='[settings.KEYCONNECT_TRUSTED_PROXIES]\ndefault = ""\n')})
    monkeypatch.setenv("KEYCONNECT_TRUSTED_PROXIES", value)
    with pytest.raises(DeployError, match="KEYCONNECT_TRUSTED_PROXIES"):
        resolve.plan(p)


def test_trusted_proxies_normal_lists_pass(make_setup, monkeypatch):
    p = make_setup({"m": module_toml("m", extra='[settings.KEYCONNECT_TRUSTED_PROXIES]\ndefault = ""\n')})
    monkeypatch.setenv("KEYCONNECT_TRUSTED_PROXIES", "10.0.0.0/8, 172.31.250.0/24 lb.corp.internal,fd00::/16")
    assert resolve.plan(p).settings["KEYCONNECT_TRUSTED_PROXIES"]


def test_required_setting_missing_adds_the_modules_missing_hint(make_setup):
    """A module says what to set when a required setting is missing (e.g. an upgrade that must reuse a value)."""
    extra = '[settings.SALT]\nrequired = true\nmissing_hint = "upgrading: set SALT to the value of MASTER"\n'
    p = make_setup({"m": module_toml("m", extra=extra)})
    with pytest.raises(DeployError, match=r"SALT is required by module m .* upgrading: set SALT to the value of"):
        resolve.plan(p)
