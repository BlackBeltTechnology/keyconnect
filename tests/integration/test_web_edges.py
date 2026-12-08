# ruff: noqa: F811  (fixtures imported from other modules are shadowed by parameters)
"""WP-web L2 edge cases on the running stack: model insight and room in the Performance tab (E426, 11.22) and a
key revoke while LiteLLM's /key/delete fails (X401, 11.41; needs the `litellm-fault` proxy of
`accounts_compose.yaml`, skipped without it), the Desktop app download list over a 0.8.0 + 0.9.0 downloads
volume (E418, 11.16; `web_release` recreates keyconnect-api on 0.9.0 and back)."""

import json
import subprocess
import uuid

import httpx
import pytest
from kcstack import LITELLM, ROOT
from test_accounts_logins import COMPOSE_A
from test_kpi_scenarios import new_group, pg_account, pg_user, seed, world  # noqa: F401 (fixtures)
from test_kpi_stream import sql
from test_web_session import _kpi, admin, groups, make_user, signed_in  # noqa: F401 (fixtures)
from web_release import OLD, VERSION, names, size

SONNET, KIMI = "anthropic/claude-sonnet-4-5", "kimi/k2"


@pytest.fixture
def fault(stack):
    p = subprocess.run(
        [*COMPOSE_A, "port", "litellm-fault", "4000"], check=False, cwd=ROOT, capture_output=True, text=True
    )
    if p.returncode != 0 or not p.stdout.strip():
        pytest.skip("litellm-fault not running: start the stack with tests/integration/accounts_compose.yaml")
    c = httpx.Client(base_url=f"http://{p.stdout.strip().splitlines()[0]}", timeout=30)
    c.post("/_fault/reset")
    yield c
    c.post("/_fault/reset")
    c.close()


def test_e426_model_insight_and_room_only_on_own_group_accounts(new_group, make_user, world):
    """11.22 (E426): sonnet served by 2 own-group accounts (30 %, 15 % room) and 1 "data" account (50 %); kimi/k2
    unmatched in Artificial Analysis: Performance shows room on exactly the 2 own accounts, model insight has
    the sonnet figures with attribution and nothing for kimi."""
    gid, gdata = new_group("perf"), new_group("data")
    ana = make_user(gid)
    b = signed_in(ana)
    pg_user(ana["id"], gid, "Ana")
    dan = f"dan-{uuid.uuid4().hex[:6]}"
    pg_user(dan, gdata, "Dan")
    a1 = pg_account(ana["id"], gid, "Ana Pro", models=[SONNET, KIMI])
    a2 = pg_account(ana["id"], gid, "Ana Max", models=[SONNET])
    d1 = pg_account(dan, gdata, "Data Pro", models=[SONNET])
    kc = world(A=a1, B=a2, D=d1, g=gid, gd=gdata)
    kc.account("A", ana["id"], "g", models=[SONNET, KIMI], used_pct=70)
    kc.account("B", ana["id"], "g", models=[SONNET], used_pct=85)
    kc.account("D", dan, "gd", models=[SONNET], used_pct=50)
    seed(ana["id"], gid, n=3, model=SONNET, ttft_ms=300, latency_ms=1200)
    seed(ana["id"], gid, n=2, model=KIMI, ttft_ms=400, latency_ms=1500)
    aa = f"aa-sonnet-{uuid.uuid4().hex[:6]}"
    payload = {
        "models": [
            {
                "aa_id": aa,
                "intelligence_index": 61,
                "median_speed_tps": 80.5,
                "median_ttft_s": 1.2,
                "price_input_per_mtok": 3,
                "price_output_per_mtok": 15,
            }
        ]
    }
    sql(f"insert into model_insight_map (aa_id, model_id, updated_at) values ('{aa}', '{SONNET}', now())")
    sql(f"insert into model_insight (fetched_at, payload) values (now(), '{json.dumps(payload)}')")
    try:
        perf = _kpi(b, "performance", scope="me", range="24h")
        assert perf.status_code == 200, perf.text
        models = {m["model"]: m for m in perf.json()["models"]}
        assert set(models) == {SONNET, KIMI}
        rooms = {r["account_id"]: r for r in models[SONNET]["room"]}
        assert set(rooms) == {a1, a2}
        assert rooms[a1]["room"] == pytest.approx(30) and rooms[a2]["room"] == pytest.approx(15)
        assert {r["unit"] for r in rooms.values()} == {"pct"}
        assert {r["label"] for r in rooms.values()} == {"Ana Pro", "Ana Max"}
        assert all(r["room"] != pytest.approx(50) for r in rooms.values())

        r = b.get("/api/web/kpi/model-insight")
        assert r.status_code == 200, r.text
        ins = r.json()
        assert ins["attribution"] == "Data from Artificial Analysis" and ins["attribution_url"]
        assert ins["fetched_at"]
        by = {m["model"]: m for m in ins["models"]}
        assert KIMI not in by
        assert by[SONNET]["intelligence_index"] == 61
        assert by[SONNET]["median_speed_tps"] == 80.5 and by[SONNET]["median_ttft_s"] == 1.2
    finally:
        sql(f"delete from model_insight where payload->'models'->0->>'aa_id' = '{aa}'")
        sql(f"delete from model_insight_map where aa_id = '{aa}'")


@pytest.fixture
def release(stack):
    import web_release

    web_release.up()
    yield
    web_release.down()


def test_e418_download_list_is_exactly_the_current_versions_installers(groups, make_user, release):
    """11.16 (E418): `downloads` holds 0.8.0 and 0.9.0, KEYCONNECT_VERSION=0.9.0: "All downloads" lists exactly
    the 10 installers of 0.9.0, each size equals the file's byte size, no 0.8.0 file appears."""
    b = signed_in(make_user(groups["platform"]))
    r = b.get("/api/web/downloads")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["version"] == VERSION
    got = {i["file_name"]: i["size_bytes"] for i in d["installers"]}
    assert got == {n: size(VERSION, i) for i, n in enumerate(names(VERSION))}
    assert OLD not in r.text
    first = d["installers"][0]
    f = b.get(first["url"])
    assert f.status_code == 200 and len(f.content) == first["size_bytes"]


@pytest.mark.xfail(
    strict=True,
    reason="known bug, also on develop 90f54fa (run-notes.md): revoke answers 204 when LiteLLM's key delete fails",
)
def test_x401_revoke_fails_when_litellm_key_delete_fails(groups, make_user, fault):
    """11.41 (X401): LiteLLM /key/delete answers 500: the revoke answers 503 (no success message), the key stays
    Active in the list and still works."""
    b = signed_in(make_user(groups["platform"]))
    csrf = b.csrf()
    r = b.post("/api/web/keys", json={"name": "laptop"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201, r.text
    key = r.json()
    auth = {"Authorization": f"Bearer {key['secret']}"}
    assert httpx.get(f"{LITELLM['a']}/v1/models", headers=auth).status_code == 200

    fault.post("/_fault", json={"path": "/key/delete", "statuses": [500, 500, 500]})
    r = b.request("DELETE", f"/api/web/keys/{key['id']}", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 503, r.text
    assert r.json()["error"]["type"] == "keyconnect_unavailable"
    assert [c["status"] for c in fault.get("/_fault/calls").json() if c["path"] == "/key/delete"][:1] == [500]

    listed = {k["id"]: k for k in b.get("/api/web/keys").json()}
    assert listed[key["id"]]["status"] == "active"
    for url in LITELLM.values():
        assert httpx.get(f"{url}/v1/models", headers=auth).status_code == 200
