"""L1 exemplar for keyconnect-api: pure in-process tests with FastAPI's TestClient. Copy this shape."""

from fastapi.testclient import TestClient
from keyconnect_api.app import create_app
from keyconnect_api.jobs import main as run_job


def test_healthz_answers_ok():
    client = TestClient(create_app())
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_unknown_job_is_a_usage_error(capsys):
    assert run_job(["nope"]) == 2
    assert "usage" in capsys.readouterr().err


def test_serves_built_web_client_when_present(tmp_path):
    (tmp_path / "index.html").write_text("<title>KeyConnect</title>")
    client = TestClient(create_app(web_dist=str(tmp_path)))
    assert "KeyConnect" in client.get("/").text
    assert client.get("/healthz").json() == {"status": "ok"}
