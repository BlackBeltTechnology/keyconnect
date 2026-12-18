"""Plugin UI serving (admin-plugin "KeyConnect plugin registered", "Plugin accepts messages only from LiteLLM",
"Admin site opens in KeyConnect the first time"; tasks 6.3, 6.13): /kc-plugin/ only on the LiteLLM admin host, framable
only by that origin, the start page, and every other page still `frame-ancestors 'none'`."""

import httpx
import pytest
from keyconnect_api.app import create_app

GW = "gateway.kc.test"


@pytest.fixture
async def site(rt, tmp_path):
    dist = tmp_path / "web"
    (dist / "kc-plugin" / "js").mkdir(parents=True)
    (dist / "index.html").write_text("<html>web client</html>")
    (dist / "kc-plugin" / "plugin.html").write_text("<html>plugin</html>")
    (dist / "kc-plugin" / "js" / "app.js").write_text("console.log(1)")
    (dist / "kc-plugin" / "js" / "plugin-start.js").write_text("location.replace('/ui/')")
    app = create_app(web_dist=str(dist))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://kc.test") as c:
        yield c


async def test_plugin_page_on_the_admin_host_framable_by_it_only(site):
    r = await site.get("/kc-plugin/", headers={"host": GW})
    assert r.status_code == 200 and "plugin" in r.text
    csp = r.headers["content-security-policy"]
    assert f"frame-ancestors https://{GW}" in csp and "'none'" not in csp.split("frame-ancestors", 1)[1]
    js = await site.get("/kc-plugin/js/app.js", headers={"host": GW})
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert (await site.get("/kc-plugin", headers={"host": GW, "x": "1"}, follow_redirects=False)).status_code in (
        307,
        308,
    )


async def test_plugin_is_404_on_other_hosts_and_other_pages_stay_unframable(site):
    for path in ("/kc-plugin/", "/kc-plugin/js/app.js", "/kc-plugin/start"):
        assert (await site.get(path, headers={"host": "kc.test"})).status_code == 404
    web = await site.get("/metrics", headers={"host": "kc.test"})
    assert "frame-ancestors 'none'" in web.headers["content-security-policy"]
    api = await site.get("/kc-plugin/api/plugin-manifest", headers={"host": GW})
    assert "frame-ancestors 'none'" in api.headers["content-security-policy"]


async def test_no_path_traversal(site):
    for path in ("/kc-plugin/%2e%2e/index.html", "/kc-plugin/js/%2e%2e/%2e%2e/index.html"):  # (httpx folds bare ..)
        r = await site.get(path, headers={"host": GW})
        assert "web client" not in r.text


async def test_start_page_sets_the_workspace_once(site):
    """D14: `/kc-plugin/start` loads the external start script (CSP: no inline script) and opens /ui/."""
    r = await site.get("/kc-plugin/start", headers={"host": GW})
    assert r.status_code == 200 and '<script src="/kc-plugin/js/plugin-start.js"></script>' in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
