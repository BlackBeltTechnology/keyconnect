"""Spike 2.13: UI_LOGO_PATH, UI_LOGO_PATH_DARK, LITELLM_FAVICON_URL on LiteLLM 1.109.1 (replica b runs
with them via ops/compose.spike-3.yaml, replica a is stock), and whether any admin API the LiteLLM
admin site uses returns a deployment api_key (or an Authorization in extra_headers) in clear text.
"""

import pathlib
import time
import uuid

import httpx
import pytest
from kcstack import FAKE_INTERNAL, LITELLM

pytestmark = pytest.mark.spike

ASSETS = pathlib.Path(__file__).parent / "assets"


def _overlay_up() -> bool:
    return httpx.get(f"{LITELLM['b']}/get_image", timeout=10).content == (ASSETS / "kc-logo.png").read_bytes()


def test_logo_and_favicon():
    if not _overlay_up():
        pytest.skip("needs ops/compose.spike-3.yaml")
    b, a = LITELLM["b"], LITELLM["a"]
    cases = {
        "/get_image": "kc-logo.png",
        "/get_image?theme=light": "kc-logo.png",
        "/get_image?theme=dark": "kc-logo-dark.png",
        "/get_favicon": "kc-favicon.ico",
    }
    for path, asset in cases.items():
        rb, ra = httpx.get(b + path), httpx.get(a + path)
        ok = rb.content == (ASSETS / asset).read_bytes()
        print(
            f"\n[brand] b {path} -> {rb.status_code} {rb.headers.get('content-type')} is {asset}: {ok};"
            f" stock a -> {ra.status_code} {ra.headers.get('content-type')} {len(ra.content)} B"
        )
        assert rb.status_code == 200 and ok
        assert ra.content != rb.content
    # local paths are not disclosed; /get_logo_url only returns http(s) URLs
    r = httpx.get(b + "/get_logo_url").json()
    print(f"[brand] /get_logo_url -> {r}")
    assert r == {"logo_url": ""}
    # the admin site's HTML links /get_favicon (next to the bundled favicon.ico)
    html = httpx.get(b + "/ui/").text
    print(
        f"[brand] /ui/ links /get_favicon: {'href="/get_favicon"' in html};"
        f" bundled favicon.ico: {'/favicon.ico' in html}"
    )
    assert 'href="/get_favicon"' in html
    theme = httpx.get(b + "/get/ui_theme_settings")
    print(f"[brand] /get/ui_theme_settings -> {theme.status_code} {theme.text[:300]}")


SECRET = "sk-SPIKE-DEPLOYMENT-SECRET-" + uuid.uuid4().hex
HDR_SECRET = "Bearer HDR-SPIKE-SECRET-" + uuid.uuid4().hex


@pytest.fixture
def deployment(litellm_admin):
    a = litellm_admin["a"]
    mid = f"spike-sec-{uuid.uuid4().hex[:8]}"
    body = {
        "model_name": mid,
        "litellm_params": {
            "model": "openai/gpt-4o",
            "api_base": FAKE_INTERNAL,
            "api_key": SECRET,
            "extra_headers": {"Authorization": HDR_SECRET, "ChatGPT-Account-Id": "acct-x"},
        },
        "model_info": {"id": mid},
    }
    r = a.post("/model/new", json=body)
    r.raise_for_status()
    print(f"\n[secrets] POST /model/new response contains api_key: {SECRET in r.text}, header: {HDR_SECRET in r.text}")
    yield a, mid
    a.post("/model/delete", json={"id": mid})


def test_admin_apis_do_not_return_deployment_secrets(deployment, fake):
    a, mid = deployment
    httpx.post(
        f"{LITELLM['a']}/v1/chat/completions",
        headers=a.headers,
        json={"model": mid, "messages": [{"role": "user", "content": "hi"}]},
        timeout=30,
    )
    paths = [
        "/model/info",
        "/v1/model/info",
        f"/model/info?litellm_model_id={mid}",
        "/v2/model/info",
        f"/v2/model/info?modelId={mid}",
        f"/model/{mid}/info",
        "/model_group/info",
        "/models",
        "/v1/models",
        f"/models/{mid}",
        "/model_hub",
        "/credentials",
        f"/credentials/by_model/{mid}",
        "/config/yaml",
        "/config/list?config_type=general_settings",
        "/get/config/callbacks",
        "/health/latest",
        "/health/history",
        f"/health?model={mid}",
        "/global/spend/models",
        "/spend/logs",
        "/model/settings",
    ]
    leaks = {}
    for p in paths:
        for rep in ("a", "b"):
            r = httpx.get(f"{LITELLM[rep]}{p}", headers=a.headers, timeout=60)
            hit = [n for n, s in (("api_key", SECRET), ("extra_headers.Authorization", HDR_SECRET)) if s in r.text]
            if rep == "a":
                print(f"[secrets] GET {p} -> {r.status_code} {len(r.content)} B leaks={hit}")
            if hit:
                leaks[f"{rep} {p}"] = hit
    # how the admin site shows the deployment
    info = a.get("/v2/model/info", params={"modelId": mid}).json()
    params = next(d for d in info["data"] if d["model_info"]["id"] == mid)["litellm_params"]
    print(f"[secrets] /v2/model/info litellm_params = {params}")
    print(f"[secrets] leaks: {leaks}")
    assert leaks == {}


def test_admin_can_repoint_api_base_and_receive_the_key(litellm_admin, fake):
    """Indirect reveal: an admin who edits only api_base (key untouched) sends the stored key to any host."""
    a = litellm_admin["a"]
    mid = f"spike-repoint-{uuid.uuid4().hex[:8]}"
    a.post(
        "/model/new",
        json={
            "model_name": mid,
            "litellm_params": {
                "model": "openai/gpt-4o",
                "api_base": "http://unreachable.invalid/v1",
                "api_key": SECRET,
            },
            "model_info": {"id": mid},
        },
    ).raise_for_status()
    try:
        r = a.patch(f"/model/{mid}/update", json={"litellm_params": {"api_base": FAKE_INTERNAL}})
        print(f"\n[repoint] PATCH /model/{{id}}/update api_base only -> {r.status_code} {r.text[:150]}")
        assert r.status_code == 200, r.text
        ok = False
        for _ in range(20):
            c = a.post("/v1/chat/completions", json={"model": mid, "messages": [{"role": "user", "content": "hi"}]})
            if c.status_code == 200:
                ok = True
                break
            time.sleep(0.5)
        got = [q["headers"].get("authorization") or q["headers"].get("Authorization") for q in fake.requests()]
        print(f"[repoint] call ok={ok}; fake received Authorization = stored key: {f'Bearer {SECRET}' in got}")
        assert f"Bearer {SECRET}" in got
    finally:
        a.post("/model/delete", json={"id": mid})
